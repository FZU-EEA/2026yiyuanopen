//! Web Mercator tile math — standard OSM/Google projection.
//!
//! Converts between (lat, lon, zoom) and tile (x, y) plus pixel offset
//! inside the tile. Tile size is 256 px (OSM standard).

#![allow(dead_code)] // raster-mode helpers, kept for future fallback paths.

use std::f64::consts::PI;

pub const TILE_SIZE: u32 = 256;

/// Result of projecting a geographic point to tile coordinates.
#[derive(Debug, Clone, Copy)]
pub struct TileCoord {
    /// Integer tile column.
    pub x: i64,
    /// Integer tile row.
    pub y: i64,
    /// Pixel offset inside the tile (0..256).
    pub px_x: f64,
    /// Pixel offset inside the tile (0..256).
    pub px_y: f64,
}

/// Web Mercator project: (lat, lon) → tile (x, y) at zoom `z`, plus the
/// pixel offset of the point within that tile (top-left origin).
pub fn project(lat: f64, lon: f64, z: u8) -> TileCoord {
    let n = (1u64 << z) as f64;
    let lat_rad = lat.to_radians();

    let world_x = (lon + 180.0) / 360.0 * n;
    let world_y = (1.0 - (lat_rad.tan() + 1.0 / lat_rad.cos()).ln() / PI) / 2.0 * n;

    let tile_x = world_x.floor() as i64;
    let tile_y = world_y.floor() as i64;
    let px_x = (world_x - world_x.floor()) * TILE_SIZE as f64;
    let px_y = (world_y - world_y.floor()) * TILE_SIZE as f64;

    TileCoord {
        x: tile_x,
        y: tile_y,
        px_x,
        px_y,
    }
}

/// Initial bearing (forward azimuth) from point a to point b, in degrees
/// 0..360 where 0 = North, 90 = East. Spherical-earth approximation —
/// adequate for sub-km demo segments.
pub fn bearing(lat_a: f64, lon_a: f64, lat_b: f64, lon_b: f64) -> f32 {
    let phi1 = lat_a.to_radians();
    let phi2 = lat_b.to_radians();
    let dlon = (lon_b - lon_a).to_radians();
    let y = dlon.sin() * phi2.cos();
    let x = phi1.cos() * phi2.sin() - phi1.sin() * phi2.cos() * dlon.cos();
    let theta = y.atan2(x).to_degrees();
    ((theta + 360.0) % 360.0) as f32
}

/// Great-circle distance in metres between two points (haversine).
pub fn distance_m(lat_a: f64, lon_a: f64, lat_b: f64, lon_b: f64) -> f64 {
    const R: f64 = 6_371_000.0;
    let phi1 = lat_a.to_radians();
    let phi2 = lat_b.to_radians();
    let dphi = (lat_b - lat_a).to_radians();
    let dlon = (lon_b - lon_a).to_radians();
    let a = (dphi / 2.0).sin().powi(2)
        + phi1.cos() * phi2.cos() * (dlon / 2.0).sin().powi(2);
    let c = 2.0 * a.sqrt().atan2((1.0 - a).sqrt());
    R * c
}

/// Move from (lat, lon) by `meters` along an initial bearing `heading_deg`.
/// Spherical-earth approximation — fine for <1 km hops.
pub fn move_along(lat: f64, lon: f64, heading_deg: f32, meters: f64) -> (f64, f64) {
    const R: f64 = 6_371_000.0;
    let delta = meters / R;
    let theta = (heading_deg as f64).to_radians();
    let phi1 = lat.to_radians();
    let lam1 = lon.to_radians();

    let phi2 = (phi1.sin() * delta.cos() + phi1.cos() * delta.sin() * theta.cos()).asin();
    let lam2 = lam1
        + (theta.sin() * delta.sin() * phi1.cos())
            .atan2(delta.cos() - phi1.sin() * phi2.sin());

    (phi2.to_degrees(), lam2.to_degrees())
}
