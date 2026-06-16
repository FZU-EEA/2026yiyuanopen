//! Unix-socket telemetry forward (bike-hci0-unify Phase 1).
//!
//! ar-glove owns hci0 in both modes, so ar-hud can no longer read the helmet via
//! its own bluer stack (that pulled up bluetoothd and black-screened bike mode).
//! Instead the hub reads the helmet's 0xFFE1 frames over raw L2CAP and relays the
//! raw bytes here; ar-hud connects to this socket and feeds them to its existing
//! `ParseState` (the frames are already `\n`-terminated `KEY:value;...` lines).

use tokio::io::AsyncWriteExt;
use tokio::net::{UnixListener, UnixStream};
use tokio::sync::broadcast;
use tracing::{info, warn};

/// Fixed runtime socket path (both services run as root, so /run is writable).
pub const SOCK_PATH: &str = "/run/ar-helmet.sock";

/// Spawn the listener. Returns a broadcast sender — push each complete helmet
/// frame (raw bytes, `\n`-terminated) and every connected ar-hud client gets it.
pub fn spawn() -> broadcast::Sender<Vec<u8>> {
    let (tx, _rx) = broadcast::channel::<Vec<u8>>(64);
    let tx_listen = tx.clone();
    tokio::spawn(async move {
        // Stale socket from a previous run would make bind() fail with EADDRINUSE.
        let _ = std::fs::remove_file(SOCK_PATH);
        let listener = match UnixListener::bind(SOCK_PATH) {
            Ok(l) => {
                info!(path = SOCK_PATH, "helmet telemetry socket listening");
                l
            }
            Err(e) => {
                warn!(error = %e, "helmet socket bind failed — ar-hud will get no telemetry");
                return;
            }
        };
        loop {
            match listener.accept().await {
                Ok((stream, _)) => {
                    info!("helmet socket: client (ar-hud) connected");
                    tokio::spawn(serve_client(stream, tx_listen.subscribe()));
                }
                Err(e) => warn!(error = %e, "helmet socket accept failed"),
            }
        }
    });
    tx
}

/// One client: forward every broadcast frame until the peer closes.
async fn serve_client(mut stream: UnixStream, mut rx: broadcast::Receiver<Vec<u8>>) {
    loop {
        match rx.recv().await {
            Ok(frame) => {
                if stream.write_all(&frame).await.is_err() {
                    info!("helmet socket: client gone");
                    return;
                }
            }
            // Slow client fell behind the ring buffer — skip ahead, keep serving.
            Err(broadcast::error::RecvError::Lagged(_)) => continue,
            Err(broadcast::error::RecvError::Closed) => return,
        }
    }
}
