//! The hot loops of the two renderers (`render.py`, `photo.py`): the nearest
//! triangle per pixel, a depth picture read off it, and the studio's light at a
//! list of points from those depth pictures. `raster_native.py` binds them;
//! the numpy code is the reference, and each function repeats its arithmetic
//! (the order of operations and where it rounds to 32 bits).

use rayon::prelude::*;
use std::collections::HashMap;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::slice::{from_raw_parts, from_raw_parts_mut};
use std::sync::{Arc, Mutex};

/// `render.CHUNK`: numpy rounds a run's depths relative to the start of the
/// chunk it falls in, so the same chunks are kept.
const CHUNK: i64 = 65536;

fn guarded(work: impl FnOnce() -> bool) -> i32 {
    match catch_unwind(AssertUnwindSafe(work)) {
        Ok(true) => 0,
        _ => 1,
    }
}

trait Real:
    Copy
    + PartialOrd
    + std::ops::Add<Output = Self>
    + std::ops::Sub<Output = Self>
    + std::ops::Mul<Output = Self>
    + std::ops::Div<Output = Self>
{
    fn of(v: f64) -> Self;
    fn wide(self) -> f64;
}
impl Real for f32 {
    fn of(v: f64) -> f32 {
        v as f32
    }
    fn wide(self) -> f64 {
        self as f64
    }
}
impl Real for f64 {
    fn of(v: f64) -> f64 {
        v
    }
    fn wide(self) -> f64 {
        self
    }
}

/// `render._visible`: false where an index is out of range.
fn visible<T: Real>(
    screen: &[T],
    tris: &[i64],
    closed: &[u8],
    width: usize,
    height: usize,
    range: (f64, f64),
    buffer: &mut [i64],
) -> bool {
    let total = closed.len();
    let bits = usize::BITS - total.leading_zeros();
    let offset = (1i64 << (60 - bits)) as f64;
    let scale = offset / (range.1 - range.0).max(1e-9);
    let zero = T::of(0.0);
    let mut used = 0i64;
    for t in 0..total {
        let mut c = [[zero; 3]; 3];
        for k in 0..3 {
            let v = tris[t * 3 + k] as usize;
            let Some(p) = screen.get(v.wrapping_mul(3)..v.wrapping_mul(3).wrapping_add(3)) else {
                return false;
            };
            c[k] = [p[0], p[1], p[2]];
        }
        let [x0, y0, d0] = c[0];
        let [x1, y1, d1] = c[1];
        let [x2, y2, d2] = c[2];
        let area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
        let flat = !(area >= T::of(1e-9) || area <= T::of(-1e-9));
        if flat || (area >= zero && closed[t] != 0) {
            continue;
        }
        let low = |a: T, b: T| if b < a { b } else { a };
        let high = |a: T, b: T| if b > a { b } else { a };
        let lo_x = (low(low(x0, x1), x2).wide().trunc() as i64).max(0);
        let hi_x = (high(high(x0, x1), x2).wide().trunc() as i64)
            .saturating_add(1)
            .min(width as i64 - 1);
        let lo_y = ((low(low(y0, y1), y2) - T::of(0.501)).wide().ceil() as i64).max(0);
        let hi_y = ((high(high(y0, y1), y2) - T::of(0.499)).wide().floor() as i64)
            .min(height as i64 - 1);
        if lo_x > hi_x || lo_y > hi_y {
            continue;
        }
        let inv = T::of(1.0) / area;
        let wx = [(y1 - y2) * inv, (y2 - y0) * inv, (y0 - y1) * inv];
        let wy = [(x2 - x1) * inv, (x0 - x2) * inv, (x1 - x0) * inv];
        let wk = [
            (x1 * y2 - x2 * y1) * inv,
            (x2 * y0 - x0 * y2) * inv,
            (x0 * y1 - x1 * y0) * inv,
        ];
        let deep = [d0, d1, d2].map(|d| (d - T::of(range.0)) * T::of(scale) + T::of(offset));
        let plane =
            [wx, wy, wk].map(|w| deep[0] * w[0] + deep[1] * w[1] + deep[2] * w[2]);
        let per_x = plane[0].wide();
        let tag = (total - t) as i64;
        for row in lo_y..=hi_y {
            let middle = row as f64 + 0.5;
            let mut first = lo_x as f64;
            let mut last = hi_x as f64;
            for i in 0..3 {
                let slope = wx[i].wide();
                let need = -1e-6 - (wy[i].wide() * middle + wk[i].wide());
                let cross = need / slope - 0.5;
                if slope > 0.0 {
                    first = first.max(cross.ceil());
                } else if slope < 0.0 {
                    last = last.min(cross.floor());
                } else if slope == 0.0 && need > 0.0 {
                    last = -1.0;
                }
            }
            if !(first <= last) {
                continue;
            }
            let start = first as i64;
            let length = last as i64 - start + 1;
            if used > 0 && used + length > CHUNK {
                used = 0;
            }
            let at = row as usize * width + start as usize;
            let here = per_x * (start as f64 + 0.5) + plane[1].wide() * middle + plane[2].wide();
            let base = here - per_x * used as f64;
            let Some(run) = buffer.get_mut(at..at + length as usize) else {
                return false;
            };
            for (k, pixel) in run.iter_mut().enumerate() {
                let z = T::of(per_x * (used + k as i64) as f64);
                let z = T::of(z.wide() + base);
                let value = ((z.wide() as i64) << bits) | tag;
                if value > *pixel {
                    *pixel = value;
                }
            }
            used += length;
        }
    }
    true
}

macro_rules! visible_entry {
    ($name:ident, $t:ty) => {
        /// # Safety
        /// `screen` holds `points * 3` values, `tris` `count * 3`, `closed`
        /// `count`, and `buffer` `height * width` zeros.
        #[no_mangle]
        pub unsafe extern "C" fn $name(
            screen: *const $t,
            points: usize,
            tris: *const i64,
            closed: *const u8,
            count: usize,
            height: usize,
            width: usize,
            low: f64,
            high: f64,
            buffer: *mut i64,
        ) -> i32 {
            guarded(|| {
                visible::<$t>(
                    from_raw_parts(screen, points * 3),
                    from_raw_parts(tris, count * 3),
                    from_raw_parts(closed, count),
                    width,
                    height,
                    (low, high),
                    from_raw_parts_mut(buffer, height * width),
                )
            })
        }
    };
}
visible_entry!(athena_raster_visible_f32, f32);
visible_entry!(athena_raster_visible_f64, f64);

/// The depth picture a `_visible` buffer stands for, over `under` where given.
///
/// # Safety
/// `buffer`, `out` and a non-null `under` each hold `count` values.
#[no_mangle]
pub unsafe extern "C" fn athena_raster_depth(
    buffer: *const i64,
    count: usize,
    bits: u32,
    unit: f64,
    low: f64,
    under: *const f32,
    out: *mut f32,
) -> i32 {
    guarded(|| {
        if bits > 60 {
            return false;
        }
        let buffer = from_raw_parts(buffer, count);
        let out = from_raw_parts_mut(out, count);
        let offset = 1i64 << (60 - bits);
        for (o, &b) in out.iter_mut().zip(buffer) {
            *o = if b == 0 {
                f32::NEG_INFINITY
            } else {
                (((b >> bits) - offset) as f64 / unit + low) as f32
            };
        }
        if !under.is_null() {
            for (o, &u) in out.iter_mut().zip(from_raw_parts(under, count)) {
                if u > *o {
                    *o = u;
                }
            }
        }
        true
    })
}

/// One direction of light and its depth picture (`photo._Depth`).
#[repr(C)]
pub struct Map {
    way: [f32; 3],
    right: [f32; 3],
    up: [f32; 3],
    toward: [f32; 3],
    u0: f32,
    v0: f32,
    scale: f32,
    /// how far a point is stood off along its normal
    off: f32,
    /// how much nearer than the picture a point may be and still be seen
    near: f32,
    side: i32,
    depth: *const f32,
}
// The pictures are only read.
unsafe impl Sync for Map {}
unsafe impl Send for Map {}

fn dot(a: [f32; 3], b: [f32; 3]) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

/// Add one direction's light on each point to `into`.
///
/// # Safety
/// `map.depth` holds `side * side` values.
unsafe fn add(map: &Map, sky: bool, points: &[f32], normals: &[f32], into: &mut [f32]) {
    let side = map.side as usize;
    let depth = from_raw_parts(map.depth, side * side);
    let spread = if sky {
        (map.way[2] as f64).max(0.12) as f32
    } else {
        1.0
    };
    for (i, total) in into.iter_mut().enumerate() {
        let n = [normals[i * 3], normals[i * 3 + 1], normals[i * 3 + 2]];
        let facing = dot(n, map.way).max(0.0);
        if !(facing > 0.0) {
            continue;
        }
        let off = [
            points[i * 3] + n[0] * map.off,
            points[i * 3 + 1] + n[1] * map.off,
            points[i * 3 + 2] + n[2] * map.off,
        ];
        let x = ((dot(off, map.right) - map.u0) * map.scale + 2.5) as i32;
        let y = (map.side as f32 - ((dot(off, map.up) - map.v0) * map.scale + 2.5)) as i32;
        let seen = if x >= 0 && x < map.side && y >= 0 && y < map.side {
            depth[y as usize * side + x as usize] <= dot(off, map.toward) + map.near
        } else {
            true
        };
        if seen {
            *total += facing / spread;
        }
    }
}

/// The pool of `threads` threads (0: rayon's own).
fn pool(threads: usize) -> Option<Arc<rayon::ThreadPool>> {
    static POOLS: Mutex<Option<HashMap<usize, Arc<rayon::ThreadPool>>>> = Mutex::new(None);
    if threads == 0 {
        return None;
    }
    let mut held = POOLS.lock().unwrap_or_else(|e| e.into_inner());
    let held = held.get_or_insert_with(HashMap::new);
    if let Some(p) = held.get(&threads) {
        return Some(p.clone());
    }
    let p = Arc::new(rayon::ThreadPoolBuilder::new().num_threads(threads).build().ok()?);
    held.insert(threads, p.clone());
    Some(p)
}

/// `photo.Lights.at`: the maps are `skies` of sky, then `keys` of key light,
/// then the rim's.
///
/// # Safety
/// `points` and `normals` hold `count * 3` values, `maps` `total` maps whose
/// pictures hold `side * side`, and each output `count`.
#[no_mangle]
pub unsafe extern "C" fn athena_raster_light(
    points: *const f32,
    normals: *const f32,
    count: usize,
    maps: *const Map,
    total: usize,
    skies: usize,
    keys: usize,
    sky: *mut f32,
    key: *mut f32,
    rim: *mut f32,
    threads: usize,
) -> i32 {
    guarded(|| {
        if skies == 0 || keys == 0 || skies + keys >= total {
            return false;
        }
        let maps = from_raw_parts(maps, total);
        if maps.iter().any(|m| m.side <= 0 || m.depth.is_null()) {
            return false;
        }
        let points = from_raw_parts(points, count * 3);
        let normals = from_raw_parts(normals, count * 3);
        let sky = from_raw_parts_mut(sky, count);
        let key = from_raw_parts_mut(key, count);
        let rim = from_raw_parts_mut(rim, count);
        // a piece of the points at a time through every picture: one picture's
        // memory is used up before the next is touched
        const PIECE: usize = 2048;
        let work = || {
            sky.par_chunks_mut(PIECE)
                .zip(key.par_chunks_mut(PIECE))
                .zip(rim.par_chunks_mut(PIECE))
                .enumerate()
                .for_each(|(i, ((sky, key), rim))| {
                    let from = i * PIECE * 3;
                    let to = from + sky.len() * 3;
                    let (p, n) = (&points[from..to], &normals[from..to]);
                    sky.fill(0.0);
                    key.fill(0.0);
                    rim.fill(0.0);
                    for (j, map) in maps.iter().enumerate() {
                        // SAFETY: the caller's promise about `maps`
                        unsafe {
                            if j < skies {
                                add(map, true, p, n, sky);
                            } else if j < skies + keys {
                                add(map, false, p, n, key);
                            } else {
                                add(map, false, p, n, rim);
                            }
                        }
                    }
                    for v in sky.iter_mut() {
                        *v /= skies as f32;
                    }
                    for v in key.iter_mut() {
                        *v /= keys as f32;
                    }
                    for v in rim.iter_mut() {
                        *v /= (total - skies - keys) as f32;
                    }
                });
        };
        on(threads, work);
        true
    })
}

/// Run `work` on the pool of `threads` threads.
fn on<R: Send>(threads: usize, work: impl FnOnce() -> R + Send) -> R {
    match pool(threads) {
        Some(p) => p.install(work),
        None => work(),
    }
}

/// `photo.draw`'s backdrop, darkened by the table's light where there is one
/// (`floor`, one value per pixel).
///
/// # Safety
/// `canvas` holds `height * width * 3`, `inner` and `outer` three, and a
/// non-null `floor` `height * width` values.
#[no_mangle]
pub unsafe extern "C" fn athena_raster_backdrop(
    canvas: *mut f32,
    height: usize,
    width: usize,
    inner: *const f32,
    outer: *const f32,
    floor: *const f32,
    threads: usize,
) -> i32 {
    guarded(|| {
        if height == 0 || width == 0 {
            return false;
        }
        let canvas = from_raw_parts_mut(canvas, height * width * 3);
        let inner = from_raw_parts(inner, 3);
        let outer = from_raw_parts(outer, 3);
        let floor = (!floor.is_null()).then(|| from_raw_parts(floor, height * width));
        on(threads, || {
            canvas
                .par_chunks_mut(width * 3)
                .enumerate()
                .for_each(|(y, row)| {
                    let down = y as f64 / height as f64 - 0.52;
                    for (x, pixel) in row.chunks_exact_mut(3).enumerate() {
                        let away = ((x as f64 / width as f64 - 0.5) * 1.15).hypot(down);
                        let b = ((away - 0.22) / 0.62).clamp(0.0, 1.0) as f32;
                        let b = b * b * (3.0 - 2.0 * b);
                        for c in 0..3 {
                            pixel[c] = inner[c] * (1.0 - b) + outer[c] * b;
                        }
                        if let Some(floor) = floor {
                            let f = floor[y * width + x];
                            for (c, tint) in [0.93f32, 0.96, 1.0].into_iter().enumerate() {
                                pixel[c] *= f + (1.0 - f) * 0.16 * tint;
                            }
                        }
                    }
                });
        });
        true
    })
}

/// The end of `photo.draw`: the shoulder above the mid tones, the mean of each
/// `s` by `s` block of light, and sRGB bytes.
///
/// # Safety
/// `canvas` holds `height * width * 3` values and `out` `(height / s) *
/// (width / s) * 3`.
#[no_mangle]
pub unsafe extern "C" fn athena_raster_finish(
    canvas: *const f32,
    height: usize,
    width: usize,
    s: usize,
    out: *mut u8,
    threads: usize,
) -> i32 {
    guarded(|| {
        // numpy adds a block of up to four in this order; larger ones it may not
        if !(1..=2).contains(&s) || width < s || height % s != 0 || width % s != 0 {
            return false;
        }
        let canvas = from_raw_parts(canvas, height * width * 3);
        let out = from_raw_parts_mut(out, height / s * (width / s) * 3);
        let shoulder = |c: f32| {
            if c > 0.72 {
                0.72 + 0.28 * (1.0 - (-(c - 0.72) / 0.28).exp())
            } else {
                c
            }
        };
        let byte = |c: f32| {
            let c = c.clamp(0.0, 1.0);
            let e = if c <= 0.0031308 {
                c * 12.92
            } else {
                1.055 * c.powf((1.0f64 / 2.4) as f32) - 0.055
            };
            (e * 255.0 + 0.5) as u8
        };
        on(threads, || {
            out.par_chunks_mut(width / s * 3)
                .enumerate()
                .for_each(|(y, row)| {
                    for (x, pixel) in row.chunks_exact_mut(3).enumerate() {
                        for c in 0..3 {
                            let mut sum = 0.0f32;
                            for dy in 0..s {
                                for dx in 0..s {
                                    let at = ((y * s + dy) * width + x * s + dx) * 3 + c;
                                    sum += shoulder(canvas[at]);
                                }
                            }
                            pixel[c] = byte(sum / (s * s) as f32);
                        }
                    }
                });
        });
        true
    })
}
