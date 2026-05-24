//! Vector map renderer — converts OSM road / water / route polylines into
//! Slint `Path { commands: ... }` SVG-style command strings.
//!
//! Data source: pre-fetched JSON at `/usr/share/ar-hud/roads.json`, produced
//! by `tools/fetch_vector_roads.py` (Overpass API). Format:
//!
//!     { "bbox":[lat_min, lon_min, lat_max, lon_max],
//!       "roads":       [[[lat,lon], ...], ...],
//!       "water_edges": [[[lat,lon], ...], ...],
//!       "route":       [[lat,lon], ...] }
//!
//! Projection: simplified Web Mercator centred on the rider. The rider sits
//! at (viewport_w/2, viewport_h - rider_bottom_margin). North is up — no
//! heading rotation (matches the existing arrow which is always vertical).
//!
//! Output: three SVG path command strings (roads / water / route), each
//! composed of `M x y L x y L x y ... M x y L x y ...` runs — one `M`
//! starts a new disjoint segment.

use std::fmt::Write;
use std::fs;
use std::path::Path;

use anyhow::{anyhow, Context, Result};
use serde::Deserialize;
use tracing::{info, warn};

/// Target zoom for the viewport: metres of world per screen pixel. At the
/// nominal 406×174 px viewport this gives ~975 m wide × ~420 m tall — about
/// the same physical area an OSM Z16 (~2.4 m/px) viewport would cover, but
/// fit to the actual map widget, not to a 256-px tile. The spec calls this
/// "Z16-ish" — a real-time situational window, not a city overview.
const M_PER_PX: f64 = 2.4;

#[derive(Debug, Deserialize)]
struct RawMap {
    #[allow(dead_code)]
    bbox: [f64; 4],
    roads: Vec<Vec<[f64; 2]>>,
    #[serde(default)]
    water_edges: Vec<Vec<[f64; 2]>>,
    #[serde(default)]
    route: Vec<[f64; 2]>,
}

/// Loaded vector map data.
pub struct VectorMap {
    roads: Vec<Vec<[f64; 2]>>,
    water_edges: Vec<Vec<[f64; 2]>>,
    route: Vec<[f64; 2]>,
}

/// Load a vector map from JSON. Returns Err if file is missing / malformed
/// so the caller can decide whether to fall back gracefully.
pub fn load<P: AsRef<Path>>(path: P) -> Result<VectorMap> {
    let bytes = fs::read(path.as_ref())
        .with_context(|| format!("read vector map {:?}", path.as_ref()))?;
    let raw: RawMap = serde_json::from_slice(&bytes)
        .with_context(|| format!("parse vector map {:?}", path.as_ref()))?;
    if raw.roads.is_empty() {
        return Err(anyhow!("vector map has zero roads"));
    }
    info!(
        path = ?path.as_ref(),
        roads = raw.roads.len(),
        water = raw.water_edges.len(),
        route = raw.route.len(),
        "vector map loaded"
    );
    Ok(VectorMap {
        roads: raw.roads,
        water_edges: raw.water_edges,
        route: raw.route,
    })
}

/// Try-load with a warning + empty fallback so the HUD still renders a
/// usable (if blank) map area when the asset is missing.
pub fn load_or_empty<P: AsRef<Path>>(path: P) -> VectorMap {
    match load(path.as_ref()) {
        Ok(m) => m,
        Err(e) => {
            warn!(error = ?e, path = ?path.as_ref(), "vector map load failed; using empty");
            VectorMap {
                roads: Vec::new(),
                water_edges: Vec::new(),
                route: Vec::new(),
            }
        }
    }
}

/// Earth radius for the equirectangular helper.
const R_M: f64 = 6_371_000.0;

/// Project (lat, lon) into viewport pixels using a local equirectangular
/// approximation centred on the rider. This is far simpler than a global
/// Web-Mercator transform and accurate to <0.1 % over the ~1 km viewport
/// span we care about. North is +y in geo terms; screen y grows downward,
/// so we flip dy.
#[inline]
fn project(
    lat: f64,
    lon: f64,
    rider_lat: f64,
    rider_lon: f64,
    viewport_w: f32,
    viewport_h: f32,
    rider_bottom_margin: f32,
) -> (f32, f32) {
    // Metres east/north of the rider.
    let dlat = (lat - rider_lat).to_radians();
    let dlon = (lon - rider_lon).to_radians();
    let cos_lat = rider_lat.to_radians().cos();
    let north_m = dlat * R_M;
    let east_m = dlon * R_M * cos_lat;

    // Pixels east / south of the rider (screen y grows down → flip north).
    let dx_px = (east_m / M_PER_PX) as f32;
    let dy_px = (-north_m / M_PER_PX) as f32;

    let cx = viewport_w / 2.0;
    let cy = viewport_h - rider_bottom_margin;
    (cx + dx_px, cy + dy_px)
}

/// Return true if a point is within the viewport (with a generous slack so
/// long line segments that span across the viewport don't get culled at
/// either endpoint).
#[inline]
fn in_viewport(px: f32, py: f32, viewport_w: f32, viewport_h: f32, slack: f32) -> bool {
    px >= -slack && px <= viewport_w + slack && py >= -slack && py <= viewport_h + slack
}

/// Emit one SVG `M x y L x y L x y ...` run for a single polyline. Skips
/// the polyline entirely if every point falls outside the (slack-padded)
/// viewport. Returns true if at least one segment was emitted.
fn emit_polyline(
    out: &mut String,
    pts: &[[f64; 2]],
    rider_lat: f64,
    rider_lon: f64,
    viewport_w: f32,
    viewport_h: f32,
    rider_bottom_margin: f32,
) -> bool {
    if pts.len() < 2 {
        return false;
    }
    let slack = viewport_w.max(viewport_h);
    // Project all points first; cheap and lets us skip whole offscreen ways.
    let mut proj: Vec<(f32, f32, bool)> = Vec::with_capacity(pts.len());
    let mut any_in = false;
    for p in pts {
        let (x, y) = project(
            p[0], p[1],
            rider_lat, rider_lon,
            viewport_w, viewport_h, rider_bottom_margin,
        );
        let inside = in_viewport(x, y, viewport_w, viewport_h, slack);
        any_in |= inside;
        proj.push((x, y, inside));
    }
    if !any_in {
        return false;
    }
    // Single M at the start, then L for each subsequent point. Slint's Path
    // accepts standard SVG-path mini-language.
    let (x0, y0, _) = proj[0];
    let _ = write!(out, "M {:.1} {:.1}", x0, y0);
    for (x, y, _) in &proj[1..] {
        let _ = write!(out, " L {:.1} {:.1}", x, y);
    }
    out.push(' ');
    true
}

/// Result of one frame's projection: three Slint Path command strings.
pub struct VectorFrame {
    pub roads_d: String,
    pub water_d: String,
    pub route_d: String,
}

impl VectorMap {
    /// Project rider (`lat`, `lon`) into the given viewport and emit Slint
    /// `Path { commands: ... }` strings for roads, water edges, and the
    /// route polyline.
    pub fn project_frame(
        &self,
        lat: f64,
        lon: f64,
        viewport_w: f32,
        viewport_h: f32,
        rider_bottom_margin: f32,
    ) -> VectorFrame {
        // Pre-size strings — typical viewport sees a few dozen visible ways
        // each averaging ~10 points → ~5 KB per layer.
        let mut roads_d = String::with_capacity(8 * 1024);
        let mut water_d = String::with_capacity(2 * 1024);
        let mut route_d = String::with_capacity(512);

        for way in &self.roads {
            emit_polyline(&mut roads_d, way, lat, lon, viewport_w, viewport_h, rider_bottom_margin);
        }
        for way in &self.water_edges {
            emit_polyline(&mut water_d, way, lat, lon, viewport_w, viewport_h, rider_bottom_margin);
        }
        if !self.route.is_empty() {
            emit_polyline(&mut route_d, &self.route, lat, lon, viewport_w, viewport_h, rider_bottom_margin);
        }

        VectorFrame { roads_d, water_d, route_d }
    }

    /// Metres-per-pixel — fixed by `M_PER_PX`. Exposed for callers that
    /// want to render a scale bar matching the actual rendered map.
    #[allow(dead_code)]
    pub fn m_per_px() -> f64 {
        M_PER_PX
    }
}
