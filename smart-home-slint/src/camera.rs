//! MJPEG over HTTP camera stream.
//!
//! Spawns a tokio task that pulls `multipart/x-mixed-replace` frames
//! from the board's `cam-mjpeg.service` at `http://<host>:8090/stream`,
//! decodes each JPEG, converts to RGBA8 and hands it to Slint via
//! `invoke_from_event_loop`. Capped at 15fps — anything faster just
//! wastes GPU bandwidth because the Mali G52 is already drawing the
//! whole dialog every frame.
//!
//! Cancellation: the task is cancelled when the `cancel` `AtomicBool`
//! is set. A successful MJPEG stream blocks for seconds between frames,
//! so we cannot rely on the read returning to observe `cancel`. Instead
//! `fetch_stream` wraps every read in a short `tokio::time::timeout`;
//! when the timeout elapses we re-check `cancel` and bail promptly.
//! This guarantees leaving the security tab / closing the camera
//! dialog actually stops the task within ~`READ_TIMEOUT` of the
//! request, even when frames are not arriving.

use image::GenericImageView;
use slint::{Image, Rgba8Pixel, SharedPixelBuffer, Weak};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
use std::time::{Duration, Instant};
use tokio::io::AsyncReadExt;

use crate::AppWindow;

const MIN_FRAME_GAP: Duration = Duration::from_millis(66); // ~15fps cap

/// Per-read timeout. Bounds how long a blocked read can hide a pending
/// `cancel`. Must be well below any human-perceptible "didn't stop"
/// window but large enough that a healthy stream's inter-frame gap
/// rarely trips it.
const READ_TIMEOUT: Duration = Duration::from_millis(500);

/// Run the MJPEG loop until `cancel` is set. On any network error,
/// backs off briefly then retries while the task is alive.
pub async fn run_mjpeg(
    url: String,
    ui_weak: Weak<AppWindow>,
    cancel: Arc<AtomicBool>,
) {
    while !cancel.load(Ordering::Relaxed) {
        match fetch_stream(&url, &ui_weak, &cancel, FrameTarget::Camera).await {
            Ok(()) => {}
            Err(e) => {
                tracing::warn!("mjpeg: {} (retry in 2s)", e);
                // Cancellable backoff — don't sleep a full 2s if the
                // task was asked to stop in the meantime.
                if sleep_or_cancelled(Duration::from_secs(2), &cancel).await {
                    return;
                }
            }
        }
    }
}

/// Doorbell-overlay variant: writes to `doorbell_frame` /
/// `doorbell_camera_online` instead of the camera-dialog properties.
pub async fn run_mjpeg_doorbell(
    url: String,
    ui_weak: Weak<AppWindow>,
    cancel: Arc<AtomicBool>,
) {
    while !cancel.load(Ordering::Relaxed) {
        match fetch_stream(&url, &ui_weak, &cancel, FrameTarget::Doorbell).await {
            Ok(()) => {}
            Err(e) => {
                tracing::warn!("mjpeg(doorbell): {} (retry in 2s)", e);
                if sleep_or_cancelled(Duration::from_secs(2), &cancel).await {
                    return;
                }
            }
        }
    }
}

/// Sleep for `dur`, but wake early (every 100ms) to re-check `cancel`.
/// Returns `true` if the wait ended because `cancel` was set.
async fn sleep_or_cancelled(dur: Duration, cancel: &Arc<AtomicBool>) -> bool {
    let deadline = Instant::now() + dur;
    while Instant::now() < deadline {
        if cancel.load(Ordering::Relaxed) {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    cancel.load(Ordering::Relaxed)
}

#[derive(Copy, Clone)]
enum FrameTarget {
    Camera,
    Doorbell,
}

async fn fetch_stream(
    url: &str,
    ui_weak: &Weak<AppWindow>,
    cancel: &Arc<AtomicBool>,
    target: FrameTarget,
) -> anyhow::Result<()> {
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(30))
        .build()?;
    let resp = client.get(url).send().await?.error_for_status()?;

    // Pull the boundary from the Content-Type header.
    let ct = resp
        .headers()
        .get(reqwest::header::CONTENT_TYPE)
        .and_then(|h| h.to_str().ok())
        .unwrap_or("")
        .to_string();
    let _boundary = parse_boundary(&ct).unwrap_or_else(|| "--frame".to_string());
    // Stream bytes through a single growing buffer; we scan for
    // boundaries + JPEG SOI/EOI to carve out frames.
    let mut reader = tokio_util_compat::ReqwestReader::new(resp);
    let mut buf: Vec<u8> = Vec::with_capacity(256 * 1024);
    let mut chunk = [0u8; 32 * 1024];
    let mut last_frame = Instant::now() - MIN_FRAME_GAP;
    // Incremental scan cursor: bytes before `scanned` are known to
    // contain no usable JPEG SOI, so the next scan can skip them
    // instead of re-walking the (up to 4MB) buffer from index 0.
    let mut scanned: usize = 0;

    loop {
        if cancel.load(Ordering::Relaxed) {
            return Ok(());
        }
        // Bound the read so a stream that blocks between frames cannot
        // hide a pending `cancel`. A timeout simply loops back to the
        // cancel-check above — it is NOT an error.
        let n = match tokio::time::timeout(READ_TIMEOUT, reader.read(&mut chunk)).await {
            Ok(r) => r?,
            Err(_) => continue, // read timed out — re-check cancel
        };
        if n == 0 {
            return Err(anyhow::anyhow!("mjpeg stream ended"));
        }
        buf.extend_from_slice(&chunk[..n]);

        // Trim unbounded growth on pathological streams.
        if buf.len() > 4 * 1024 * 1024 {
            let drop = buf.len() - 1024 * 1024;
            buf.drain(0..drop);
            scanned = scanned.saturating_sub(drop);
        }

        // Scan for JPEG start (FF D8) and end (FF D9). We deliberately
        // ignore the multipart boundary text — SOI/EOI framing is
        // self-delimiting and tolerates servers that omit CRLF between
        // boundary and header.
        loop {
            match find_jpeg_frame(&buf, scanned) {
                FrameScan::Found { start, end } => {
                    // Throttle to ~15fps: if not enough time elapsed,
                    // skip this frame but still advance the buffer so
                    // we don't lag behind.
                    let now = Instant::now();
                    if now.duration_since(last_frame) >= MIN_FRAME_GAP {
                        let frame = &buf[start..=end];
                        if let Ok(img) = image::load_from_memory_with_format(
                            frame,
                            image::ImageFormat::Jpeg,
                        ) {
                            let (w, h) = img.dimensions();
                            let rgba = img.into_rgba8();
                            // SharedPixelBuffer<Rgba8Pixel> is Send; Image is not.
                            // Transport the pixel buffer across the event-loop
                            // boundary, then construct Image on the UI thread.
                            let pixels: SharedPixelBuffer<Rgba8Pixel> =
                                SharedPixelBuffer::clone_from_slice(rgba.as_raw(), w, h);
                            let ui_weak = ui_weak.clone();
                            let t = target;
                            let _ = slint::invoke_from_event_loop(move || {
                                if let Some(ui) = ui_weak.upgrade() {
                                    match t {
                                        FrameTarget::Camera => {
                                            ui.set_camera_frame(Image::from_rgba8(pixels));
                                            ui.set_camera_online(true);
                                        }
                                        FrameTarget::Doorbell => {
                                            ui.set_doorbell_frame(Image::from_rgba8(pixels));
                                            ui.set_doorbell_camera_online(true);
                                        }
                                    }
                                }
                            });
                            last_frame = now;
                        }
                    }
                    // Drop everything up to and including the EOI so we
                    // can find the next frame; reset the scan cursor.
                    buf.drain(0..=end);
                    scanned = 0;
                }
                FrameScan::NeedMore { scanned_to } => {
                    // No complete frame yet — remember how far we got so
                    // the next chunk's scan resumes from here.
                    scanned = scanned_to;
                    break;
                }
            }
        }
    }
}

fn parse_boundary(content_type: &str) -> Option<String> {
    for part in content_type.split(';') {
        let part = part.trim();
        if let Some(b) = part.strip_prefix("boundary=") {
            return Some(format!("--{}", b.trim_matches('"')));
        }
    }
    None
}

/// Result of an incremental JPEG-frame scan.
enum FrameScan {
    /// A complete frame: (soi_index, eoi_index_inclusive).
    Found { start: usize, end: usize },
    /// No complete frame yet; `scanned_to` is a safe cursor for the
    /// next scan (no usable SOI strictly before it).
    NeedMore { scanned_to: usize },
}

/// Find the first complete JPEG frame in `buf`, beginning the search at
/// `from`. Returns `FrameScan::Found` with absolute indices, or
/// `FrameScan::NeedMore` with a cursor to resume from on the next call.
///
/// Incremental: callers pass the cursor returned by the previous
/// `NeedMore` so a 4MB buffer is not re-walked from 0 on every chunk.
/// The 0xFF byte search uses `memchr` so the common no-marker stretches
/// are skipped at memory-scan speed.
fn find_jpeg_frame(buf: &[u8], from: usize) -> FrameScan {
    // Cap the SOI search so a partial 0xFF at the very end is re-checked
    // next time (we need buf[i+1] available).
    let mut i = from;
    while i + 1 < buf.len() {
        // Jump straight to the next 0xFF.
        match memchr::memchr(0xff, &buf[i..buf.len() - 1]) {
            Some(off) => i += off,
            None => {
                // No 0xFF in range — nothing to find; resume near the
                // tail next time (keep last byte in case it is 0xFF).
                return FrameScan::NeedMore {
                    scanned_to: buf.len().saturating_sub(1),
                };
            }
        }
        if buf[i + 1] == 0xd8 {
            // Found SOI at i. Look for EOI (FF D9) after it.
            let mut j = i + 2;
            while j + 1 < buf.len() {
                match memchr::memchr(0xff, &buf[j..buf.len() - 1]) {
                    Some(off) => j += off,
                    None => {
                        // SOI found but EOI not yet — resume the SOI
                        // cursor at this SOI so we don't lose it.
                        return FrameScan::NeedMore { scanned_to: i };
                    }
                }
                if buf[j + 1] == 0xd9 {
                    return FrameScan::Found { start: i, end: j + 1 };
                }
                j += 1;
            }
            return FrameScan::NeedMore { scanned_to: i };
        }
        i += 1;
    }
    FrameScan::NeedMore {
        scanned_to: buf.len().saturating_sub(1),
    }
}

// Reqwest's Response implements futures Stream<Bytes> but not AsyncRead
// directly; this shim adapts it without pulling a whole compat crate.
mod tokio_util_compat {
    use bytes::Bytes;
    use reqwest::Response;
    use std::pin::Pin;
    use std::task::{Context, Poll};
    use tokio::io::AsyncRead;

    pub struct ReqwestReader {
        stream: Pin<Box<dyn futures_util::Stream<Item = reqwest::Result<Bytes>> + Send + 'static>>,
        leftover: Bytes,
    }

    impl ReqwestReader {
        pub fn new(resp: Response) -> Self {
            Self {
                stream: Box::pin(resp.bytes_stream()),
                leftover: Bytes::new(),
            }
        }
    }

    impl AsyncRead for ReqwestReader {
        fn poll_read(
            mut self: Pin<&mut Self>,
            cx: &mut Context<'_>,
            buf: &mut tokio::io::ReadBuf<'_>,
        ) -> Poll<std::io::Result<()>> {
            if !self.leftover.is_empty() {
                let take = self.leftover.len().min(buf.remaining());
                buf.put_slice(&self.leftover[..take]);
                self.leftover = self.leftover.slice(take..);
                return Poll::Ready(Ok(()));
            }
            match self.stream.as_mut().poll_next(cx) {
                Poll::Ready(Some(Ok(bytes))) => {
                    let take = bytes.len().min(buf.remaining());
                    buf.put_slice(&bytes[..take]);
                    if take < bytes.len() {
                        self.leftover = bytes.slice(take..);
                    }
                    Poll::Ready(Ok(()))
                }
                Poll::Ready(Some(Err(e))) => Poll::Ready(Err(std::io::Error::new(
                    std::io::ErrorKind::Other,
                    e.to_string(),
                ))),
                Poll::Ready(None) => Poll::Ready(Ok(())),
                Poll::Pending => Poll::Pending,
            }
        }
    }
}
