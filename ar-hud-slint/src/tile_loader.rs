//! OSM tile loader with disk cache and background fetch thread.
//!
//! Architecture:
//!   * `TileLoader` is a small handle (Arc<Inner>) shared between the
//!     Slint timer (foreground) and a single background worker thread.
//!   * Foreground calls `get(z, x, y) -> Option<PathBuf>`. If the tile
//!     file exists on disk it returns the path immediately. Otherwise
//!     it enqueues a fetch request and returns None; the worker will
//!     write the file in the background, picked up on a later tick.
//!   * Tiles are PNG bytes from `tile.openstreetmap.org`. OSM tile-usage
//!     policy requires (1) a real User-Agent identifying the app and
//!     (2) aggressive client-side caching — both implemented here.
//!
//! Cache layout: `/tmp/ar-hud-tiles/{z}/{x}/{y}.png`

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tracing::{debug, warn};

const USER_AGENT: &str = "ar-hud/1.0 (https://github.com/local; contact local)";
const CACHE_ROOT: &str = "/tmp/ar-hud-tiles";

#[derive(Clone)]
pub struct TileLoader {
    inner: Arc<Inner>,
}

struct Inner {
    /// Inflight + queued tiles so we don't re-enqueue identical requests.
    pending: Mutex<HashSet<(u8, i64, i64)>>,
    tx: Sender<(u8, i64, i64)>,
}

impl TileLoader {
    pub fn new() -> Self {
        let (tx, rx) = channel::<(u8, i64, i64)>();
        let inner = Arc::new(Inner {
            pending: Mutex::new(HashSet::new()),
            tx,
        });

        // Background fetcher — single thread, blocking reqwest. Plenty fast
        // for 4–9 tiles at a time; sequential helps stay polite on OSM.
        let inner_bg = inner.clone();
        std::thread::Builder::new()
            .name("tile-fetcher".into())
            .spawn(move || {
                let client = match reqwest::blocking::Client::builder()
                    .user_agent(USER_AGENT)
                    .timeout(Duration::from_secs(15))
                    .build()
                {
                    Ok(c) => c,
                    Err(e) => {
                        warn!(error = %e, "tile-fetcher: client build failed; thread exiting");
                        return;
                    }
                };

                while let Ok((z, x, y)) = rx.recv() {
                    let path = tile_path(z, x, y);
                    if path.exists() {
                        // Already cached by a previous run; drop from pending.
                        inner_bg.pending.lock().unwrap().remove(&(z, x, y));
                        continue;
                    }
                    let url = format!(
                        "https://tile.openstreetmap.org/{}/{}/{}.png",
                        z, x, y
                    );
                    match fetch_one(&client, &url, &path) {
                        Ok(()) => debug!(z, x, y, "tile cached"),
                        Err(e) => warn!(z, x, y, error = %e, "tile fetch failed"),
                    }
                    inner_bg.pending.lock().unwrap().remove(&(z, x, y));
                }
            })
            .expect("tile-fetcher thread spawn failed");

        Self { inner }
    }

    /// Return the on-disk path for tile (z, x, y) if cached. If not, enqueue
    /// a background fetch and return None.
    pub fn get(&self, z: u8, x: i64, y: i64) -> Option<PathBuf> {
        let path = tile_path(z, x, y);
        if path.exists() {
            return Some(path);
        }
        // Enqueue if not already in flight.
        let mut pending = self.inner.pending.lock().unwrap();
        if pending.insert((z, x, y)) {
            let _ = self.inner.tx.send((z, x, y));
        }
        None
    }
}

fn tile_path(z: u8, x: i64, y: i64) -> PathBuf {
    Path::new(CACHE_ROOT)
        .join(z.to_string())
        .join(x.to_string())
        .join(format!("{}.png", y))
}

fn fetch_one(
    client: &reqwest::blocking::Client,
    url: &str,
    out: &Path,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let resp = client.get(url).send()?;
    if !resp.status().is_success() {
        return Err(format!("HTTP {}", resp.status()).into());
    }
    let bytes = resp.bytes()?;
    if let Some(parent) = out.parent() {
        std::fs::create_dir_all(parent)?;
    }
    // Write atomically via a tmp sibling — avoids partial reads.
    let tmp = out.with_extension("png.part");
    std::fs::write(&tmp, &bytes)?;
    std::fs::rename(&tmp, out)?;
    Ok(())
}
