//! MVT mbtiles 直读矢量地图渲染器（方案 A2）。
//!
//! 替代 `vector_map.rs` 的 GeoJSON 数据源，直接从 SQLite mbtiles 文件中按需
//! 拉取 Mapbox Vector Tile（MVT）并解码，然后投影到 Slint Path command 字符串。

#![allow(dead_code)] // VectorFrame fields are kept even when main.rs only reads a subset
//!
//! # 数据流
//! ```text
//! mbtiles (SQLite)
//!   └─ SELECT tile_data WHERE zoom=Z, col=X, row=Y_tms
//!        └─ gzip 解压 → MVT protobuf (mvt-reader)
//!             └─ 按图层筛选 feature (LineString / MultiLineString / Polygon / MultiPolygon)
//!                  └─ MVT 本地坐标 (0..extent) → 地理坐标 → viewport 像素 → SVG path string
//! ```
//!
//! # 坐标系约定
//! - MBTiles 使用 TMS y 坐标（y 翻转）：`y_tms = (1<<z) - 1 - y_xyz`
//! - MVT 内部坐标 0..extent（默认 4096）左上原点，x 向右，y 向下
//! - 投影公式：等矩形局部近似（与 vector_map.rs 保持一致，精度 <0.1%）
//!
//! # 图层映射（OpenMapTiles schema / planetiler 默认 profile）
//! - `transportation` → roads_major_d（class=motorway/trunk/primary）+ roads_minor_d（其余）
//! - `water`          → water_d
//! - `building`       → buildings_d（多边形轮廓取外环）
//! - `route`          → route_d（自定义图层，本工具 gen_mbtiles.py 写入）
//!
//! 缺少某图层时输出空字符串，不影响其他图层渲染。

use std::fmt::Write as _;
use std::path::Path;
use std::sync::Mutex;

use anyhow::{Context, Result};
use flate2::read::GzDecoder;
use mvt_reader::Reader;
use rusqlite::Connection;
use std::io::Read;
use tracing::{debug, warn};

// ── 投影常数（与 vector_map.rs 保持一致）─────────────────────────────────

/// 米/像素。0.4 m/px → 406px wide viewport ≈ 162 m × 70 m，城市路口级别，
/// 能看清左/右转 / 小巷分叉。
const M_PER_PX: f64 = 0.4;
/// 地球平均半径（米）。
const R_M: f64 = 6_371_000.0;

// ── 公共数据结构 ──────────────────────────────────────────────────────────

/// 一帧渲染结果：五条 Slint Path 命令字符串 + 道路识别。
pub struct VectorFrame {
    pub roads_d: String,
    pub water_d: String,
    pub route_d: String,
    pub buildings_d: String,
    pub roads_major_d: String,
    /// 距骑手 ≤35 m 的最近带名道路 —— 当前所在道路。
    pub cur_road: Option<String>,
    /// 沿行进方向正前方第一条横穿的异名道路：(名字, 距离米)。
    pub next_road: Option<(String, f32)>,
}

// ── MbtilesMap ────────────────────────────────────────────────────────────

pub struct MbtilesMap {
    conn: Mutex<Connection>,
    zoom: u8,
}

impl MbtilesMap {
    /// 打开 mbtiles 文件。失败时返回 Err，调用者可降级到 fallback。
    pub fn open(path: &Path) -> Result<Self> {
        let conn = Connection::open(path)
            .with_context(|| format!("打开 mbtiles {:?}", path))?;

        // 读取 zoom 范围，取 maxzoom（细节最多）。
        let zoom: u8 = conn
            .query_row(
                "SELECT CAST(value AS INTEGER) FROM metadata WHERE name='maxzoom'",
                [],
                |row| row.get::<_, i64>(0),
            )
            .unwrap_or(14) as u8;

        // 如果没有 metadata 表则说明文件损坏
        conn.execute_batch("PRAGMA journal_mode=WAL;")
            .unwrap_or_default();

        tracing::info!(path = ?path, zoom, "mbtiles opened");
        Ok(Self {
            conn: Mutex::new(conn),
            zoom,
        })
    }

    /// 根据骑手位置计算一帧的 Slint Path 命令字符串。
    ///
    /// - `lat`/`lon`：骑手当前 GPS（WGS84）
    /// - `viewport_w`/`viewport_h`：地图 widget 像素尺寸
    /// - `rider_bottom_margin`：骑手箭头到 viewport 底边的像素距离
    pub fn project_frame(
        &self,
        lat: f64,
        lon: f64,
        heading_deg: f32,
        viewport_w: f32,
        viewport_h: f32,
        rider_bottom_margin: f32,
    ) -> VectorFrame {
        // Heading-up rotation angle (radians, clockwise from north).
        let heading_rad = (heading_deg as f64).to_radians();
        let mut roads_major_d = String::with_capacity(16 * 1024);
        let mut roads_d = String::with_capacity(32 * 1024);
        let mut water_d = String::with_capacity(4 * 1024);
        let mut buildings_d = String::with_capacity(8 * 1024);
        let mut route_d = String::with_capacity(1024);

        let z = self.zoom;

        // 带名道路命中表 (名字, 骑手最小距离px, 正前方横穿距离px)——瓦片切割
        // 会把一条路拆成多个 feature，循环后按名字聚合取最小。
        let mut road_hits: Vec<(String, f32, f32)> = Vec::new();

        // 骑手所在 tile（XYZ）及左右上下各扩 1 块（3×3 = 9 块）
        let (cx, cy_xyz) = latlon_to_tile(lat, lon, z);
        let tiles: Vec<(i64, i64)> = (-1i64..=1)
            .flat_map(|dx| (-1i64..=1).map(move |dy| (cx + dx, cy_xyz + dy)))
            .collect();

        let conn = self.conn.lock().unwrap();

        for (tx, ty_xyz) in tiles {
            if tx < 0 || ty_xyz < 0 {
                continue;
            }
            let n = 1i64 << z;
            if tx >= n || ty_xyz >= n {
                continue;
            }
            // MBTiles TMS y
            let ty_tms = n - 1 - ty_xyz;

            let tile_data = match query_tile(&conn, z, tx, ty_tms) {
                Some(d) => d,
                None => continue,
            };

            // gzip 解压（mbtiles pbf 通常 gzip 压缩）
            let raw = match decompress_tile(&tile_data) {
                Ok(r) => r,
                Err(e) => {
                    warn!(tx, ty_xyz, error = ?e, "tile decompress failed, skipping");
                    continue;
                }
            };

            // MVT 解码
            let reader = match Reader::new(raw) {
                Ok(r) => r,
                Err(e) => {
                    warn!(tx, ty_xyz, error = ?format!("{:?}", e), "MVT decode failed");
                    continue;
                }
            };

            let layer_names = match reader.get_layer_names() {
                Ok(n) => n,
                Err(_) => continue,
            };

            // tile 的地理 bbox（经纬度）
            let bbox = tile_bbox(z, tx, ty_xyz);

            for (idx, name) in layer_names.iter().enumerate() {
                let features = match reader.get_features(idx) {
                    Ok(f) => f,
                    Err(_) => continue,
                };

                // 图层 extent（默认 4096）
                let extent = reader
                    .get_layer_metadata()
                    .ok()
                    .and_then(|layers| layers.get(idx).map(|l| l.extent))
                    .unwrap_or(4096) as f64;

                for feature in &features {
                    // 按图层分类到输出字符串
                    let class_str: Option<&str> = feature
                        .properties
                        .as_ref()
                        .and_then(|p| p.get("class"))
                        .and_then(|v| if let mvt_reader::feature::Value::String(s) = v { Some(s.as_str()) } else { None });

                    let target: &mut String = match name.as_str() {
                        "transportation" => {
                            // 跳过铁路
                            if matches!(class_str, Some("rail") | Some("transit")) {
                                continue;
                            }
                            // 当前/前方道路识别：带名字的道路进几何扫描
                            let road_name: Option<&str> = feature
                                .properties
                                .as_ref()
                                .and_then(|p| p.get("name"))
                                .and_then(|v| if let mvt_reader::feature::Value::String(s) = v { Some(s.as_str()) } else { None });
                            if let Some(nm) = road_name {
                                if !nm.is_empty() {
                                    let (d_px, ahead_px) = scan_named_road(
                                        feature, bbox, extent,
                                        lat, lon, heading_rad,
                                        viewport_w, viewport_h, rider_bottom_margin,
                                    );
                                    road_hits.push((nm.to_string(), d_px, ahead_px));
                                }
                            }
                            if matches!(class_str, Some("motorway") | Some("trunk") | Some("primary") | Some("secondary")) {
                                &mut roads_major_d
                            } else {
                                &mut roads_d
                            }
                        }
                        "water" => &mut water_d,
                        "building" => &mut buildings_d,
                        "route" => &mut route_d,
                        _ => continue,
                    };

                    emit_geometry(
                        target,
                        feature,
                        bbox,
                        extent,
                        lat, lon, heading_rad,
                        viewport_w, viewport_h,
                        rider_bottom_margin,
                    );
                }
            }

            debug!(tx, ty_xyz, layers = layer_names.len(), "tile processed");
        }

        // 聚合同名命中(瓦片切割把一条路拆成多个 feature)——各取最小值。
        let mut cur: Option<(String, f32)> = None;
        for (nm, d_px, _) in &road_hits {
            let better = match &cur {
                None => true,
                Some((_, best)) => d_px < best,
            };
            if better {
                cur = Some((nm.clone(), *d_px));
            }
        }
        let cur_road = match cur {
            Some((nm, d_px)) if (d_px as f64) * M_PER_PX <= 35.0 => Some(nm),
            _ => None,
        };
        let mut next: Option<(String, f32)> = None;
        for (nm, _, ahead_px) in &road_hits {
            if *ahead_px == f32::MAX || Some(nm) == cur_road.as_ref() {
                continue;
            }
            let better = match &next {
                None => true,
                Some((_, best)) => ahead_px < best,
            };
            if better {
                next = Some((nm.clone(), *ahead_px));
            }
        }
        let next_road = next.map(|(nm, px)| (nm, (px as f64 * M_PER_PX) as f32));

        VectorFrame {
            roads_d,
            water_d,
            route_d,
            buildings_d,
            roads_major_d,
            cur_road,
            next_road,
        }
    }

    /// 米/像素（供 UI 绘制比例尺用）。
    #[allow(dead_code)]
    pub fn m_per_px() -> f64 {
        M_PER_PX
    }
}

/// 骑手(视口空间固定点 cx,cy)相对某带名道路要素的两个量(单位px):
/// (点到折线最小距离, 正前方最近横穿距离)。heading-up 投影下行进方向
/// 恒为 -y,"按现在这样走会到达" = 折线段横穿铅垂线 x=cx 且交点在骑手
/// 上方。没有横穿时第二个值为 f32::MAX。
fn scan_named_road(
    geom: &mvt_reader::feature::Feature,
    bbox: (f64, f64, f64, f64),
    extent: f64,
    rider_lat: f64,
    rider_lon: f64,
    heading_rad: f64,
    viewport_w: f32,
    viewport_h: f32,
    rider_bottom_margin: f32,
) -> (f32, f32) {
    use geo_types::Geometry as G;
    let cx = viewport_w / 2.0;
    let cy = viewport_h - rider_bottom_margin;
    let mut min_d = f32::MAX;
    let mut ahead = f32::MAX;

    macro_rules! project {
        ($mx:expr, $my:expr) => {
            mvt_to_viewport(
                $mx, $my, bbox, extent,
                rider_lat, rider_lon, heading_rad,
                viewport_w, viewport_h, rider_bottom_margin,
            )
        };
    }

    let mut scan = |pts: &[(f32, f32)]| {
        for w in pts.windows(2) {
            let (x1, y1) = w[0];
            let (x2, y2) = w[1];
            let d = dist_point_segment(cx, cy, x1, y1, x2, y2);
            if d < min_d {
                min_d = d;
            }
            if (x1 < cx) != (x2 < cx) && (x2 - x1).abs() > f32::EPSILON {
                let t = (cx - x1) / (x2 - x1);
                let yc = y1 + t * (y2 - y1);
                if yc < cy && cy - yc < ahead {
                    ahead = cy - yc;
                }
            }
        }
    };

    match &geom.geometry {
        G::LineString(ls) => {
            let pts: Vec<(f32, f32)> = ls.0.iter().map(|c| project!(c.x, c.y)).collect();
            scan(&pts);
        }
        G::MultiLineString(mls) => {
            for ls in &mls.0 {
                let pts: Vec<(f32, f32)> = ls.0.iter().map(|c| project!(c.x, c.y)).collect();
                scan(&pts);
            }
        }
        _ => {}
    }
    (min_d, ahead)
}

/// 点 (px,py) 到线段 (x1,y1)-(x2,y2) 的欧氏距离。
fn dist_point_segment(px: f32, py: f32, x1: f32, y1: f32, x2: f32, y2: f32) -> f32 {
    let dx = x2 - x1;
    let dy = y2 - y1;
    let len2 = dx * dx + dy * dy;
    let t = if len2 <= f32::EPSILON {
        0.0
    } else {
        (((px - x1) * dx + (py - y1) * dy) / len2).clamp(0.0, 1.0)
    };
    let qx = x1 + t * dx;
    let qy = y1 + t * dy;
    ((px - qx) * (px - qx) + (py - qy) * (py - qy)).sqrt()
}

/// Project a polyline (lat/lon waypoints) into a Slint Path `M x y L x y …`
/// command string using the same equirectangular + heading-up rotation as
/// the mbtiles roads. Use for GPS-sim route / planned route overlays.
pub fn project_polyline(
    points: &[(f64, f64)],
    rider_lat: f64,
    rider_lon: f64,
    heading_deg: f32,
    viewport_w: f32,
    viewport_h: f32,
    rider_bottom_margin: f32,
) -> String {
    if points.len() < 2 {
        return String::new();
    }
    let heading_rad = (heading_deg as f64).to_radians();
    let cos_lat = rider_lat.to_radians().cos();
    let cx = viewport_w / 2.0;
    let cy = viewport_h - rider_bottom_margin;
    let (sin_h, cos_h) = heading_rad.sin_cos();

    let mut out = String::with_capacity(points.len() * 16);
    for (i, (lat, lon)) in points.iter().enumerate() {
        let dlat = (lat - rider_lat).to_radians();
        let dlon = (lon - rider_lon).to_radians();
        let north_m = dlat * R_M;
        let east_m  = dlon * R_M * cos_lat;
        let dx = east_m / M_PER_PX;
        let dy = -north_m / M_PER_PX;
        let rx = dx * cos_h + dy * sin_h;
        let ry = -dx * sin_h + dy * cos_h;
        let px = cx + rx as f32;
        let py = cy + ry as f32;
        let cmd = if i == 0 { 'M' } else { 'L' };
        let _ = write!(out, "{} {:.1} {:.1} ", cmd, px, py);
    }
    out
}

// ── SQLite 查询 ───────────────────────────────────────────────────────────

fn query_tile(conn: &Connection, z: u8, tx: i64, ty_tms: i64) -> Option<Vec<u8>> {
    conn.query_row(
        "SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
        rusqlite::params![z as i64, tx, ty_tms],
        |row| row.get::<_, Vec<u8>>(0),
    )
    .ok()
}

// ── gzip 解压 ─────────────────────────────────────────────────────────────

fn decompress_tile(data: &[u8]) -> Result<Vec<u8>> {
    if data.starts_with(&[0x1f, 0x8b]) {
        // gzip
        let mut decoder = GzDecoder::new(data);
        let mut out = Vec::with_capacity(data.len() * 4);
        decoder.read_to_end(&mut out).context("gzip decode failed")?;
        Ok(out)
    } else if data.starts_with(&[0x78, 0x9c])
        || data.starts_with(&[0x78, 0x01])
        || data.starts_with(&[0x78, 0xda])
        || data.starts_with(&[0x78, 0x5e])
    {
        // zlib deflate（Python zlib.compress 默认产生 78 9c）
        use flate2::read::ZlibDecoder;
        let mut decoder = ZlibDecoder::new(data);
        let mut out = Vec::with_capacity(data.len() * 4);
        decoder.read_to_end(&mut out).context("zlib decode failed")?;
        Ok(out)
    } else {
        // 裸 protobuf，直接用
        Ok(data.to_vec())
    }
}

// ── tile 坐标计算 ─────────────────────────────────────────────────────────

/// (lat, lon) → (tile_x, tile_y_xyz) at zoom z
fn latlon_to_tile(lat: f64, lon: f64, z: u8) -> (i64, i64) {
    use std::f64::consts::PI;
    let n = (1i64 << z) as f64;
    let x = ((lon + 180.0) / 360.0 * n).floor() as i64;
    let lat_r = lat.to_radians();
    let y = ((1.0 - (lat_r.tan() + 1.0 / lat_r.cos()).ln() / PI) / 2.0 * n).floor() as i64;
    (x.clamp(0, n as i64 - 1), y.clamp(0, n as i64 - 1))
}

/// tile (z, x, y_xyz) → 地理 bbox (lon_min, lat_min, lon_max, lat_max)
fn tile_bbox(z: u8, x: i64, y_xyz: i64) -> (f64, f64, f64, f64) {
    use std::f64::consts::PI;
    let n = (1i64 << z) as f64;
    let lon_min = x as f64 / n * 360.0 - 180.0;
    let lon_max = (x + 1) as f64 / n * 360.0 - 180.0;
    let lat_max = (PI * (1.0 - 2.0 * y_xyz as f64 / n)).sinh().atan().to_degrees();
    let lat_min = (PI * (1.0 - 2.0 * (y_xyz + 1) as f64 / n)).sinh().atan().to_degrees();
    (lon_min, lat_min, lon_max, lat_max)
}

// ── 坐标投影 ──────────────────────────────────────────────────────────────

/// MVT 本地整数坐标 (0..extent) → 视口像素 (x_px, y_px)
///
/// 先通过 tile bbox 还原为地理坐标（经纬度），再做局部等矩形投影。
#[inline]
#[allow(clippy::too_many_arguments)]
fn mvt_to_viewport(
    mx: f32,
    my: f32,
    bbox: (f64, f64, f64, f64),
    extent: f64,
    rider_lat: f64,
    rider_lon: f64,
    heading_rad: f64,
    viewport_w: f32,
    viewport_h: f32,
    rider_bottom_margin: f32,
) -> (f32, f32) {
    let (lon_min, lat_min, lon_max, lat_max) = bbox;
    // MVT x 向右，y 向下（左上原点）→ 还原经纬度
    let lon = lon_min + (mx as f64 / extent) * (lon_max - lon_min);
    let lat = lat_max - (my as f64 / extent) * (lat_max - lat_min);

    // 等矩形局部投影
    let dlat = (lat - rider_lat).to_radians();
    let dlon = (lon - rider_lon).to_radians();
    let cos_lat = rider_lat.to_radians().cos();
    let north_m = dlat * R_M;
    let east_m = dlon * R_M * cos_lat;

    let dx_px = (east_m / M_PER_PX) as f64;       // +east
    let dy_px = (-north_m / M_PER_PX) as f64;     // +south (screen y grows down, north → -y)

    // Heading-up rotation: rotate (dx, dy) so the rider's heading direction
    // points UP. heading 0° = north already up = no rotation.
    // rotated_x = dx*cos θ + dy*sin θ
    // rotated_y = -dx*sin θ + dy*cos θ
    let (sin_h, cos_h) = heading_rad.sin_cos();
    let rx = dx_px * cos_h + dy_px * sin_h;
    let ry = -dx_px * sin_h + dy_px * cos_h;

    let cx = viewport_w / 2.0;
    let cy = viewport_h - rider_bottom_margin;
    (cx + rx as f32, cy + ry as f32)
}

/// 视口裁剪（带 slack 防止线段端点恰在边界被丢弃）
#[inline]
fn in_viewport(px: f32, py: f32, viewport_w: f32, viewport_h: f32) -> bool {
    let slack = viewport_w.max(viewport_h);
    px >= -slack && px <= viewport_w + slack && py >= -slack && py <= viewport_h + slack
}

// ── geometry 发射 ─────────────────────────────────────────────────────────

/// 把一组像素坐标序列写成 SVG `M x y L x y ...` 追加到 out。
fn emit_coords(out: &mut String, pts: &[(f32, f32)], viewport_w: f32, viewport_h: f32) {
    if pts.len() < 2 {
        return;
    }
    let any_in = pts.iter().any(|(x, y)| in_viewport(*x, *y, viewport_w, viewport_h));
    if !any_in {
        return;
    }
    let _ = write!(out, "M {:.1} {:.1}", pts[0].0, pts[0].1);
    for (x, y) in &pts[1..] {
        let _ = write!(out, " L {:.1} {:.1}", x, y);
    }
    out.push(' ');
}

/// 把 MVT feature geometry 转换为 SVG path 命令追加到 out。
#[allow(clippy::too_many_arguments)]
fn emit_geometry(
    out: &mut String,
    geom: &mvt_reader::feature::Feature,
    bbox: (f64, f64, f64, f64),
    extent: f64,
    rider_lat: f64,
    rider_lon: f64,
    heading_rad: f64,
    viewport_w: f32,
    viewport_h: f32,
    rider_bottom_margin: f32,
) {
    use geo_types::Geometry as G;

    macro_rules! project {
        ($mx:expr, $my:expr) => {
            mvt_to_viewport(
                $mx, $my, bbox, extent,
                rider_lat, rider_lon, heading_rad,
                viewport_w, viewport_h, rider_bottom_margin,
            )
        };
    }

    match &geom.geometry {
        G::LineString(ls) => {
            let pts: Vec<(f32, f32)> = ls.0.iter().map(|c| project!(c.x, c.y)).collect();
            emit_coords(out, &pts, viewport_w, viewport_h);
        }
        G::MultiLineString(mls) => {
            for ls in &mls.0 {
                let pts: Vec<(f32, f32)> = ls.0.iter().map(|c| project!(c.x, c.y)).collect();
                emit_coords(out, &pts, viewport_w, viewport_h);
            }
        }
        G::Polygon(poly) => {
            // 只取外环轮廓
            let pts: Vec<(f32, f32)> = poly.exterior().0.iter().map(|c| project!(c.x, c.y)).collect();
            emit_coords(out, &pts, viewport_w, viewport_h);
        }
        G::MultiPolygon(mpoly) => {
            for poly in &mpoly.0 {
                let pts: Vec<(f32, f32)> = poly.exterior().0.iter().map(|c| project!(c.x, c.y)).collect();
                emit_coords(out, &pts, viewport_w, viewport_h);
            }
        }
        // Point / MultiPoint 在 road/water/building 场景下忽略
        _ => {}
    }
}
