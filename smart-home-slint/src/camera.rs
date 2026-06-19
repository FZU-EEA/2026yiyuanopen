//! MJPEG over HTTP camera stream.
//!
//! Spawns a tokio task that pulls `multipart/x-mixed-replace` frames
//! from the board's `cam-mjpeg.service` at `http://<host>:8090/stream`,
//! decodes each JPEG, converts to RGBA8 and hands it to Slint via
//! `invoke_from_event_loop`. Capped at 15fps — anything faster just
//! wastes GPU bandwidth because the Mali G52 is already drawing the
//! whole dialog every frame.
//!
//! The task is cancelled when the `cancel` oneshot/watch fires (we use
//! `AtomicBool` for simplicity since ordering is relaxed here).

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
                tokio::time::sleep(Duration::from_secs(2)).await;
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
                tokio::time::sleep(Duration::from_secs(2)).await;
            }
        }
    }
}

/// LiDAR BEV variant: writes to `lidar_frame` / `lidar_online`,
/// fed by the board's lidar-bev.service at http://127.0.0.1:8091/stream.
pub async fn run_mjpeg_lidar(
    url: String,
    ui_weak: Weak<AppWindow>,
    cancel: Arc<AtomicBool>,
) {
    while !cancel.load(Ordering::Relaxed) {
        match fetch_stream(&url, &ui_weak, &cancel, FrameTarget::Lidar).await {
            Ok(()) => {}
            Err(e) => {
                tracing::warn!("mjpeg(lidar): {} (retry in 2s)", e);
                tokio::time::sleep(Duration::from_secs(2)).await;
            }
        }
    }
}

#[derive(Copy, Clone)]
enum FrameTarget {
    Camera,
    Doorbell,
    Lidar,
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
    // LiDAR BEV gets a faster cap (30fps) so pan/zoom feels smooth; the
    // camera/doorbell stay at 15fps where extra frames just burn bandwidth.
    let min_gap = match target {
        FrameTarget::Lidar => Duration::from_millis(33),
        _ => MIN_FRAME_GAP,
    };
    let mut last_frame = Instant::now() - min_gap;

    loop {
        if cancel.load(Ordering::Relaxed) {
            return Ok(());
        }
        let n = reader.read(&mut chunk).await?;
        if n == 0 {
            return Err(anyhow::anyhow!("mjpeg stream ended"));
        }
        buf.extend_from_slice(&chunk[..n]);

        // Trim unbounded growth on pathological streams.
        if buf.len() > 4 * 1024 * 1024 {
            buf.drain(0..buf.len() - 1024 * 1024);
        }

        // Scan for JPEG start (FF D8) and end (FF D9). We deliberately
        // ignore the multipart boundary text — SOI/EOI framing is
        // self-delimiting and tolerates servers that omit CRLF between
        // boundary and header.
        while let Some((start, end)) = find_jpeg_frame(&buf) {
            // Throttle to min_gap: if not enough time elapsed, skip this
            // frame but still advance the buffer so we don't lag behind.
            let now = Instant::now();
            if now.duration_since(last_frame) >= min_gap {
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
                                FrameTarget::Lidar => {
                                    ui.set_lidar_frame(Image::from_rgba8(pixels));
                                    ui.set_lidar_online(true);
                                }
                            }
                        }
                    });
                    last_frame = now;
                }
            }
            // Drop everything up to and including the EOI so we can
            // find the next frame.
            buf.drain(0..=end);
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

/// Find the first complete JPEG frame in `buf`. Returns (soi_index, eoi_index_inclusive).
fn find_jpeg_frame(buf: &[u8]) -> Option<(usize, usize)> {
    let mut i = 0;
    // Look for SOI (FF D8).
    while i + 1 < buf.len() {
        if buf[i] == 0xff && buf[i + 1] == 0xd8 {
            // Look for EOI (FF D9) after SOI.
            let mut j = i + 2;
            while j + 1 < buf.len() {
                if buf[j] == 0xff && buf[j + 1] == 0xd9 {
                    return Some((i, j + 1));
                }
                j += 1;
            }
            return None;
        }
        i += 1;
    }
    None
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
