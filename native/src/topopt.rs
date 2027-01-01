//! The topology optimizer's solver (`kernel/athena_kernel/topopt.py`, class `Solver`):
//! conjugate gradients on the cells that hold material, with a geometric multigrid
//! preconditioner. The numpy code is the reference; what is the same to the last bit and
//! what is not is in docs/design/TOPOLOGY.md, "The native solver".
//!
//! NO ANSWER DEPENDS ON THE THREAD COUNT: a sum over nodes takes its cells in order, a sum
//! over a vector is made in fixed pieces that are then added in order.
//!
//! No entry point lets a panic out: each answers a code and the caller uses numpy.

use rayon::prelude::*;
use std::ops::{Add, Mul};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::OnceLock;

const LEVELS: usize = 4;
/// A level with fewer unknowns than this is solved directly (`topopt.DIRECT`).
const DIRECT: usize = 5000;
/// Nodes or cells of one piece of parallel work, and numbers of one piece of a vector.
const PIECE: usize = 512;
const RUN: usize = 8192;
const NONE: u32 = u32::MAX;
/// A cell's corners, in the order of the element matrices (`topopt.CORNERS`).
const CORNERS: [[usize; 3]; 8] =
    [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]];

/// `AI_CAD_NATIVE_THREADS` threads, else one a core.
fn pool() -> Option<&'static rayon::ThreadPool> {
    static POOL: OnceLock<Option<rayon::ThreadPool>> = OnceLock::new();
    POOL.get_or_init(|| {
        let stated = std::env::var("AI_CAD_NATIVE_THREADS").ok().and_then(|s| s.trim().parse().ok());
        let count = stated
            .filter(|k: &usize| *k > 0)
            .unwrap_or_else(|| std::thread::available_parallelism().map_or(1, |k| k.get()));
        rayon::ThreadPoolBuilder::new().num_threads(count.min(256)).build().ok()
    })
    .as_ref()
}

// ── arithmetic, compiled for what the processor has ─────────────────────────

trait Real: Copy + Default + Send + Sync + Add<Output = Self> + Mul<Output = Self> {
    fn fused(self, a: Self, b: Self) -> Self;
    fn wide(self) -> f64;
    fn of(x: f64) -> Self;
}

macro_rules! real {
    ($t:ty) => {
        impl Real for $t {
            #[inline(always)]
            fn fused(self, a: Self, b: Self) -> Self {
                a.mul_add(b, self)
            }
            #[inline(always)]
            fn wide(self) -> f64 {
                self as f64
            }
            #[inline(always)]
            fn of(x: f64) -> Self {
                x as $t
            }
        }
    };
}
real!(f32);
real!(f64);

#[inline(always)]
fn more<T: Real, const FUSED: bool>(sum: T, a: T, b: T) -> T {
    if FUSED { sum.fused(a, b) } else { sum + a * b }
}

/// Per cell: its nodal values times the element matrix times its modulus. Each sum runs
/// over the matrix's rows in order, fused where the processor can.
#[inline(always)]
fn cells_body<T: Real, const D: usize, const M: usize, const FUSED: bool>(
    at: &[[u32; 8]], e: &[T], ke: &[[T; M]; M], u: &[T], out: &mut [T],
) {
    for c in 0..at.len() {
        let mut w = [T::default(); M];
        for corner in 0..8 {
            let node = at[c][corner] as usize * D;
            let from = &u[node..node + D];
            for d in 0..D {
                let row = &ke[corner * D + d];
                for j in 0..M {
                    w[j] = more::<T, FUSED>(w[j], from[d], row[j]);
                }
            }
        }
        let to = &mut out[c * M..(c + 1) * M];
        for j in 0..M {
            to[j] = w[j] * e[c];
        }
    }
}

/// The dot product of two vectors of one length, in 16 running sums.
#[inline(always)]
fn dot_body<const FUSED: bool>(a: &[f64], b: &[f64]) -> f64 {
    let b = &b[..a.len()];
    let whole = a.len() / 16 * 16;
    let mut s = [0.0f64; 16];
    let mut i = 0;
    while i < whole {
        let (x, y) = (&a[i..i + 16], &b[i..i + 16]);
        for k in 0..16 {
            s[k] = more::<f64, FUSED>(s[k], x[k], y[k]);
        }
        i += 16;
    }
    let mut rest = 0.0;
    for k in whole..a.len() {
        rest = more::<f64, FUSED>(rest, a[k], b[k]);
    }
    for k in 0..8 {
        s[k] += s[k + 8];
    }
    for k in 0..4 {
        s[k] += s[k + 4];
    }
    (s[0] + s[2]) + (s[1] + s[3]) + rest
}

/// y -= a x
#[inline(always)]
fn less_body<const FUSED: bool>(y: &mut [f64], a: f64, x: &[f64]) {
    let x = &x[..y.len()];
    for k in 0..y.len() {
        y[k] = more::<f64, FUSED>(y[k], -a, x[k]);
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Has {
    Plain,
    #[cfg(target_arch = "x86_64")]
    Avx2,
    #[cfg(target_arch = "x86_64")]
    Avx512,
}

fn has() -> Has {
    #[cfg(target_arch = "x86_64")]
    {
        if is_x86_feature_detected!("avx512f") && is_x86_feature_detected!("avx512vl")
            && is_x86_feature_detected!("fma") {
            return Has::Avx512;
        }
        if is_x86_feature_detected!("avx2") && is_x86_feature_detected!("fma") {
            return Has::Avx2;
        }
    }
    Has::Plain
}

/// Every 64-bit Arm fuses; an x86 without AVX2 may not, and doing it in software is slow.
const PLAIN_FUSES: bool = cfg!(target_arch = "aarch64");

macro_rules! dispatched {
    ($name:ident, $body:ident, $two:ident, $five:ident,
     [$($g:tt)*], [$($p:ident),*], ($($a:ident: $t:ty),*) $(-> $r:ty)?) => {
        #[cfg(target_arch = "x86_64")]
        #[target_feature(enable = "avx2,fma")]
        unsafe fn $two<$($g)*>($($a: $t),*) $(-> $r)? { $body::<$($p,)* true>($($a),*) }
        #[cfg(target_arch = "x86_64")]
        #[target_feature(enable = "avx512f,avx512vl,avx2,fma")]
        unsafe fn $five<$($g)*>($($a: $t),*) $(-> $r)? { $body::<$($p,)* true>($($a),*) }
        #[inline]
        fn $name<$($g)*>(has: Has, $($a: $t),*) $(-> $r)? {
            match has {
                Has::Plain => $body::<$($p,)* PLAIN_FUSES>($($a),*),
                // SAFETY: `has()` found these features on this processor.
                #[cfg(target_arch = "x86_64")]
                Has::Avx2 => unsafe { $two::<$($p),*>($($a),*) },
                #[cfg(target_arch = "x86_64")]
                Has::Avx512 => unsafe { $five::<$($p),*>($($a),*) },
            }
        }
    };
}
dispatched!(cells, cells_body, cells_avx2, cells_avx512, [T: Real, const D: usize, const M: usize],
            [T, D, M], (at: &[[u32; 8]], e: &[T], ke: &[[T; M]; M], u: &[T], out: &mut [T]));
dispatched!(dot, dot_body, dot_avx2, dot_avx512, [], [], (a: &[f64], b: &[f64]) -> f64);
dispatched!(less, less_body, less_avx2, less_avx512, [], [], (y: &mut [f64], a: f64, x: &[f64]));

fn long_dot(has: Has, a: &[f64], b: &[f64]) -> f64 {
    let parts: Vec<f64> =
        a.par_chunks(RUN).zip(b.par_chunks(RUN)).map(|(a, b)| dot(has, a, b)).collect();
    parts.iter().sum()
}

// ── one grid of the multigrid ───────────────────────────────────────────────

/// Which cells touch each node: `cell * 8 + corner`, in the order of the cells.
struct Touching {
    ptr: Vec<u32>,
    of: Vec<u32>,
}

/// The cells of one grid that are in the solve and their nodes, both in the grid's order.
struct Mesh {
    n: [usize; 3],
    cells: Vec<[u32; 3]>,
    nodes: Vec<[u32; 3]>,
    at: Vec<[u32; 8]>,
    /// Per node of the whole grid, its number here (or NONE).
    number: Vec<u32>,
    touching: Touching,
}

impl Mesh {
    fn new(n: [usize; 3], cells: Vec<[u32; 3]>) -> Mesh {
        let (sy, sx) = (n[2] + 1, (n[1] + 1) * (n[2] + 1));
        let steps: [usize; 8] = std::array::from_fn(|c| {
            CORNERS[c][0] * sx + CORNERS[c][1] * sy + CORNERS[c][2]
        });
        let mut number = vec![NONE; (n[0] + 1) * sx];
        let first = |c: &[u32; 3]| c[0] as usize * sx + c[1] as usize * sy + c[2] as usize;
        for c in &cells {
            for s in steps {
                number[first(c) + s] = 0;
            }
        }
        let mut nodes = Vec::new();
        for (id, slot) in number.iter_mut().enumerate() {
            if *slot != NONE {
                *slot = nodes.len() as u32;
                nodes.push([(id / sx) as u32, (id % sx / sy) as u32, (id % sy) as u32]);
            }
        }
        let at: Vec<[u32; 8]> =
            cells.iter().map(|c| std::array::from_fn(|k| number[first(c) + steps[k]])).collect();
        let mut ptr = vec![0u32; nodes.len() + 1];
        for c in &at {
            for &node in c {
                ptr[node as usize + 1] += 1;
            }
        }
        for k in 0..nodes.len() {
            ptr[k + 1] += ptr[k];
        }
        let (mut next, mut of) = (ptr.clone(), vec![0u32; at.len() * 8]);
        for (c, corners) in at.iter().enumerate() {
            for (k, &node) in corners.iter().enumerate() {
                of[next[node as usize] as usize] = (c * 8 + k) as u32;
                next[node as usize] += 1;
            }
        }
        Mesh { n, cells, nodes, at, number, touching: Touching { ptr, of } }
    }

    fn touching(&self, node: usize) -> &[u32] {
        &self.touching.of[self.touching.ptr[node] as usize..self.touching.ptr[node + 1] as usize]
    }
}

/// A matrix of D x D blocks by rows, a block's numbers by columns.
struct Blocks<T, const D: usize> {
    ptr: Vec<u32>,
    col: Vec<u32>,
    val: Vec<[[T; D]; D]>,
}

impl<T: Real, const D: usize> Blocks<T, D> {
    /// out = A x. Every row's sum takes its columns in order.
    fn times(&self, x: &[T], out: &mut [T]) {
        out.par_chunks_mut(D * PIECE).enumerate().for_each(|(piece, out)| {
            for (k, y) in out.chunks_exact_mut(D).enumerate() {
                let row = piece * PIECE + k;
                let mut sum = [T::default(); D];
                for q in self.ptr[row] as usize..self.ptr[row + 1] as usize {
                    let (block, from) = (&self.val[q], self.col[q] as usize * D);
                    let v = &x[from..from + D];
                    for c in 0..D {
                        for r in 0..D {
                            sum[r] = sum[r] + block[c][r] * v[c];
                        }
                    }
                }
                y.copy_from_slice(&sum);
            }
        });
    }
}

/// One number per pair of nodes, the same for each of a node's unknowns.
struct Weights {
    ptr: Vec<u32>,
    col: Vec<u32>,
    val: Vec<f32>,
}

impl Weights {
    fn times<const D: usize>(&self, x: &[f32], out: &mut [f32]) {
        out.par_chunks_mut(D * PIECE).enumerate().for_each(|(piece, out)| {
            for (k, y) in out.chunks_exact_mut(D).enumerate() {
                let row = piece * PIECE + k;
                let mut sum = [0f32; D];
                for q in self.ptr[row] as usize..self.ptr[row + 1] as usize {
                    let from = self.col[q] as usize * D;
                    let v = &x[from..from + D];
                    for d in 0..D {
                        sum[d] += self.val[q] * v[d];
                    }
                }
                y.copy_from_slice(&sum);
            }
        });
    }

    /// Trilinear, from the nodes of *below* to those of *mesh* on cells half the size, and
    /// its transpose.
    fn between(mesh: &Mesh, below: &Mesh) -> (Weights, Weights) {
        let (sy, sx) = (below.n[2] + 1, (below.n[1] + 1) * (below.n[2] + 1));
        let mut up = Weights { ptr: vec![0], col: vec![], val: vec![] };
        let mut ptr = vec![0u32; below.nodes.len() + 1];
        for p in &mesh.nodes {
            // the coarse nodes in the grid's order: along x, then y, then z
            for i in 0..=p[0] & 1 {
                for j in 0..=p[1] & 1 {
                    for k in 0..=p[2] & 1 {
                        let id = (p[0] / 2 + i) as usize * sx + (p[1] / 2 + j) as usize * sy
                            + (p[2] / 2 + k) as usize;
                        up.col.push(below.number[id]);
                        up.val.push(0.5f32.powi((p[0] & 1) as i32 + (p[1] & 1) as i32 + (p[2] & 1) as i32));
                        ptr[below.number[id] as usize + 1] += 1;
                    }
                }
            }
            up.ptr.push(up.col.len() as u32);
        }
        for k in 0..below.nodes.len() {
            ptr[k + 1] += ptr[k];
        }
        let mut next = ptr.clone();
        let mut down = Weights { ptr, col: vec![0; up.col.len()], val: vec![0.0; up.col.len()] };
        for row in 0..mesh.nodes.len() {
            for q in up.ptr[row] as usize..up.ptr[row + 1] as usize {
                let to = &mut next[up.col[q] as usize];
                down.col[*to as usize] = row as u32;
                down.val[*to as usize] = up.val[q];
                *to += 1;
            }
        }
        (up, down)
    }
}

/// A coarse level: its damped inverse diagonal, its matrix, and the ways from and to the
/// level above it.
struct Coarse<const D: usize> {
    matrix: Blocks<f32, D>,
    inverse: Vec<f32>,
    up: Weights,
    down: Weights,
}

// ── the coarsest level: a Cholesky factor inside the matrix's envelope ──────

/// L with A = L L', each row kept from its first number to the diagonal. The nodes are
/// numbered along the grid's longest axis last, which keeps rows short.
struct Envelope {
    order: Vec<u32>,
    first: Vec<u32>,
    ptr: Vec<usize>,
    val: Vec<f64>,
    inverse: Vec<f64>,
}

impl Envelope {
    fn new<const D: usize>(has: Has, mesh: &Mesh, a: &Blocks<f64, D>, lift: &[f64]) -> Option<Envelope> {
        const PANEL: usize = 48;
        let nodes = mesh.nodes.len();
        let mut axes = [0usize, 1, 2];
        axes.sort_by_key(|&k| std::cmp::Reverse(mesh.n[k]));
        let mut order: Vec<u32> = (0..nodes as u32).collect();
        order.sort_by_key(|&i| axes.map(|k| mesh.nodes[i as usize][k]));
        let mut place = vec![0u32; nodes];
        for (new, &old) in order.iter().enumerate() {
            place[old as usize] = new as u32;
        }
        let size = nodes * D;
        let (mut first, mut ptr) = (Vec::with_capacity(size), vec![0usize]);
        for (new, &old) in order.iter().enumerate() {
            let old = old as usize;
            let low = a.col[a.ptr[old] as usize..a.ptr[old + 1] as usize]
                .iter().map(|&c| place[c as usize]).min().unwrap_or(new as u32).min(new as u32);
            for d in 0..D {
                first.push(low * D as u32);
                ptr.push(ptr[ptr.len() - 1] + new * D + d + 1 - low as usize * D);
            }
        }
        let mut val = vec![0.0f64; ptr[size]];
        for (new, &old) in order.iter().enumerate() {
            for q in a.ptr[old as usize] as usize..a.ptr[old as usize + 1] as usize {
                let col = place[a.col[q] as usize] as usize;
                if col > new {
                    continue;
                }
                for r in 0..D {
                    let row = new * D + r;
                    for c in 0..D {
                        if col * D + c <= row {
                            val[ptr[row] + col * D + c - first[row] as usize] = a.val[q][c][r];
                        }
                    }
                }
            }
            for d in 0..D {
                val[ptr[new * D + d + 1] - 1] += lift[old as usize * D + d];
            }
        }
        let mut inverse = vec![0.0f64; size];
        {
            let mut rows: Vec<&mut [f64]> = Vec::with_capacity(size);
            let mut left = val.as_mut_slice();
            for k in 0..size {
                let (row, rest) = left.split_at_mut(ptr[k + 1] - ptr[k]);
                rows.push(row);
                left = rest;
            }
            let first = &first;
            // the numbers of row i in the columns of *done*, the rows from *start*
            let reduce = |i: usize, row: &mut [f64], start: usize, done: &[&mut [f64]], inverse: &[f64]| {
                let fi = first[i] as usize;
                for j in start.max(fi)..start + done.len() {
                    let (other, fj) = (&done[j - start], first[j] as usize);
                    let low = fi.max(fj);
                    let sum = dot(has, &row[low - fi..j - fi], &other[low - fj..j - fj]);
                    row[j - fi] = (row[j - fi] - sum) * inverse[j];
                }
            };
            for start in (0..size).step_by(PANEL) {
                let end = (start + PANEL).min(size);
                let (panel, below) = rows[start..].split_at_mut(end - start);
                for i in start..end {
                    let (done, rest) = panel.split_at_mut(i - start);
                    let row = &mut *rest[0];
                    reduce(i, row, start, done, &inverse);
                    let last = row.len() - 1;
                    let pivot = row[last] - dot(has, &row[..last], &row[..last]);
                    if !(pivot > 0.0) || !pivot.is_finite() {
                        return None;
                    }
                    row[last] = pivot.sqrt();
                    inverse[i] = 1.0 / row[last];
                }
                // `first` does not always rise, so the last row that reaches back is looked for
                let far = (end..size).rev().find(|&i| (first[i] as usize) < end).map_or(end, |i| i + 1);
                let (panel, inverse) = (&*panel, &inverse);
                below[..far - end].par_iter_mut().enumerate().with_min_len(8).for_each(|(k, row)| {
                    reduce(end + k, row, start, panel, inverse);
                });
            }
        }
        Some(Envelope { order, first, ptr, val, inverse })
    }

    fn solve<const D: usize>(&self, has: Has, b: &[f32]) -> Vec<f32> {
        let size = self.first.len();
        let row = |i: usize| &self.val[self.ptr[i]..self.ptr[i + 1] - 1];
        let mut y = vec![0.0f64; size];
        for (new, &old) in self.order.iter().enumerate() {
            for d in 0..D {
                y[new * D + d] = b[old as usize * D + d] as f64;
            }
        }
        for i in 0..size {
            let sum = dot(has, row(i), &y[self.first[i] as usize..i]);
            y[i] = (y[i] - sum) * self.inverse[i];
        }
        for i in (0..size).rev() {
            let v = y[i] * self.inverse[i];
            y[i] = v;
            less(has, &mut y[self.first[i] as usize..i], v, row(i));
        }
        let mut out = vec![0f32; size];
        for (new, &old) in self.order.iter().enumerate() {
            for d in 0..D {
                out[old as usize * D + d] = y[new * D + d] as f32;
            }
        }
        out
    }
}

// ── the solver ──────────────────────────────────────────────────────────────

/// What a density gives: everything a solve reads.
struct Ready<const D: usize> {
    mesh: Mesh,
    dof: Vec<u32>,
    free: Vec<bool>,
    e: Vec<f64>,
    e32: Vec<f32>,
    inverse: Vec<f32>,
    coarse: Vec<Coarse<D>>,
    direct: Option<Envelope>,
}

pub struct Solver<const D: usize, const M: usize> {
    has: Has,
    n: [usize; 3],
    ke: [[f64; M]; M],
    ke32: [[f32; M]; M],
    held: Vec<bool>,
    /// The trilinear weights of each child's corners in its parent's.
    share: [[[f64; 8]; 8]; 8],
    /// Each child's whole matrix, taken to its parent's nodes.
    scaled: Vec<[[f64; M]; M]>,
    top: f64,
    start: Vec<f64>,
    ready: Option<Ready<D>>,
}

/// I' K I for the child whose weights are *share*.
fn taken_up<const D: usize, const M: usize>(share: &[[f64; 8]; 8], k: &[[f64; M]; M]) -> [[f64; M]; M] {
    let mut half = [[0.0; M]; M];               // K I
    for r in 0..M {
        for child in 0..8 {
            for q in 0..8 {
                let w = share[child][q];
                if w != 0.0 {
                    for d in 0..D {
                        half[r][q * D + d] += k[r][child * D + d] * w;
                    }
                }
            }
        }
    }
    let mut out = [[0.0; M]; M];
    for child in 0..8 {
        for q in 0..8 {
            let w = share[child][q];
            if w != 0.0 {
                for d in 0..D {
                    for c in 0..M {
                        out[q * D + d][c] += w * half[child * D + d][c];
                    }
                }
            }
        }
    }
    out
}

/// The matrix of a grid from its cells' own.
fn assembled<const D: usize, const M: usize>(mesh: &Mesh, k: &[[[f64; M]; M]]) -> Blocks<f64, D> {
    type Row<const D: usize> = (Vec<u32>, Vec<[[f64; D]; D]>, Vec<u32>);
    let pieces = mesh.nodes.len().div_ceil(64);
    let rows: Vec<Row<D>> = (0..pieces).into_par_iter().map(|piece| {
        let (mut col, mut val, mut len) = (Vec::new(), Vec::new(), Vec::new());
        for node in piece * 64..((piece + 1) * 64).min(mesh.nodes.len()) {
            // the 27 nodes round this one, in the grid's order
            let (mut ids, mut sum) = ([NONE; 27], [[[0.0f64; D]; D]; 27]);
            for &t in mesh.touching(node) {
                let (cell, a) = (t as usize / 8, t as usize % 8);
                for b in 0..8 {
                    let step = |k: usize| 1 + CORNERS[b][k] - CORNERS[a][k];
                    let slot = step(0) * 9 + step(1) * 3 + step(2);
                    ids[slot] = mesh.at[cell][b];
                    for c in 0..D {
                        for r in 0..D {
                            sum[slot][c][r] += k[cell][a * D + r][b * D + c];
                        }
                    }
                }
            }
            let before = col.len();
            for slot in 0..27 {
                if ids[slot] != NONE {
                    col.push(ids[slot]);
                    val.push(sum[slot]);
                }
            }
            len.push((col.len() - before) as u32);
        }
        (col, val, len)
    }).collect();
    let mut out = Blocks { ptr: vec![0u32], col: vec![], val: vec![] };
    for (col, val, len) in rows {
        out.col.extend(col);
        out.val.extend(val);
        for k in len {
            out.ptr.push(out.ptr[out.ptr.len() - 1] + k);
        }
    }
    out
}

impl<const D: usize, const M: usize> Solver<D, M> {
    fn new(n: [usize; 3], ke: &[f64], held: &[u8], top: f64, start: &[f64]) -> Self {
        let ke: [[f64; M]; M] = std::array::from_fn(|r| std::array::from_fn(|c| ke[r * M + c]));
        let share = std::array::from_fn(|child: usize| std::array::from_fn(|corner: usize| {
            std::array::from_fn(|q: usize| (0..3).map(|k| {
                let x = (CORNERS[child][k] + CORNERS[corner][k]) as f64 / 2.0;
                if CORNERS[q][k] == 1 { x } else { 1.0 - x }
            }).product())
        }));
        let scaled = (0..8).map(|c| taken_up::<D, M>(&share[c], &ke)).collect();
        Solver { has: has(), n, ke, ke32: ke.map(|r| r.map(|v| v as f32)),
                 held: held.iter().map(|&h| h != 0).collect(), share, scaled, top,
                 start: start.to_vec(), ready: None }
    }

    /// Take the moduli *e* of the *active* cells. False: this density has no factor.
    fn setup(&mut self, e: &[f64], active: &[u8]) -> bool {
        self.ready = None;
        let (n, has) = (self.n, self.has);
        let (mut cells, mut moduli) = (Vec::new(), Vec::new());
        for id in 0..active.len() {
            if active[id] != 0 {
                cells.push([(id / (n[1] * n[2])) as u32, (id / n[2] % n[1]) as u32, (id % n[2]) as u32]);
                moduli.push(e[id]);
            }
        }
        let (e, mesh) = (moduli, Mesh::new(n, cells));
        let mut dof = Vec::with_capacity(mesh.nodes.len() * D);
        for p in &mesh.nodes {
            let id = (p[0] as usize * (n[1] + 1) + p[1] as usize) * (n[2] + 1) + p[2] as usize;
            dof.extend((0..D).map(|d| (id * D + d) as u32));
        }
        let free: Vec<bool> = dof.iter().map(|&i| !self.held[i as usize]).collect();
        let damp = (4.0 / (3.0 * self.top)) as f32;
        let mut inverse = vec![0f32; dof.len()];
        for (node, to) in inverse.chunks_exact_mut(D).enumerate() {
            for d in 0..D {
                if free[node * D + d] {
                    let mut sum = 0.0;
                    for &t in mesh.touching(node) {
                        let k = t as usize % 8 * D + d;
                        sum += e[t as usize / 8] * self.ke[k][k];
                    }
                    to[d] = damp * ((1.0 / sum) as f32);
                }
            }
        }

        let mut coarse: Vec<Coarse<D>> = Vec::new();
        let mut last: Option<(Mesh, Blocks<f64, D>, Vec<f64>)> = None;
        let mut k: Vec<[[f64; M]; M]> = Vec::new();         // the matrices of the cells of `last`
        for depth in 1..LEVELS {
            let above = last.as_ref().map_or(&mesh, |l| &l.0);
            let n = above.n;
            if n.iter().any(|k| k % 2 != 0) || n.iter().any(|&k| k < 4)
                || (depth > 1 && D * above.nodes.len() < DIRECT) {
                break;
            }
            let cn = n.map(|k| k / 2);
            let place = |c: &[u32; 3]| {
                (c[0] as usize / 2 * cn[1] + c[1] as usize / 2) * cn[2] + c[2] as usize / 2
            };
            let mut number = vec![NONE; cn[0] * cn[1] * cn[2]];
            for c in &above.cells {
                number[place(c)] = 0;
            }
            let mut cells = Vec::new();
            for (id, slot) in number.iter_mut().enumerate() {
                if *slot != NONE {
                    *slot = cells.len() as u32;
                    cells.push([(id / (cn[1] * cn[2])) as u32, (id / cn[2] % cn[1]) as u32, (id % cn[2]) as u32]);
                }
            }
            let mut children = vec![[NONE; 8]; cells.len()];
            for (i, c) in above.cells.iter().enumerate() {
                let odd = c.map(|v| v as usize % 2);
                let child = [[[0, 4], [3, 7]], [[1, 5], [2, 6]]][odd[0]][odd[1]][odd[2]];
                children[number[place(c)] as usize][child] = i as u32;
            }
            k = children.par_iter().with_min_len(16).map(|children| {
                let mut sum = [[0.0; M]; M];
                let mut add = |by: f64, m: &[[f64; M]; M]| {
                    for (s, m) in sum.iter_mut().zip(m) {
                        for (s, m) in s.iter_mut().zip(m) {
                            *s += by * m;
                        }
                    }
                };
                for (child, &i) in children.iter().enumerate().filter(|(_, &i)| i != NONE) {
                    let i = i as usize;
                    if depth > 1 {
                        add(1.0, &taken_up::<D, M>(&self.share[child], &k[i]));
                        continue;
                    }
                    let open: [bool; M] =
                        std::array::from_fn(|q| free[mesh.at[i][q / D] as usize * D + q % D]);
                    if open.iter().all(|&o| o) {
                        add(e[i], &self.scaled[child]);
                    } else {
                        let own = std::array::from_fn(|r| std::array::from_fn(|c| {
                            if open[r] && open[c] { self.ke[r][c] } else { 0.0 }
                        }));
                        add(e[i], &taken_up::<D, M>(&self.share[child], &own));
                    }
                }
                sum
            }).collect();
            let below = Mesh::new(cn, cells);
            let a = assembled::<D, M>(&below, &k);
            let mut diag = Vec::with_capacity(below.nodes.len() * D);
            for node in 0..below.nodes.len() {
                // every node of a cell is in its own row
                for q in a.ptr[node] as usize..a.ptr[node + 1] as usize {
                    if a.col[q] as usize == node {
                        diag.extend((0..D).map(|d| a.val[q][d][d]));
                    }
                }
            }
            let most = diag.iter().fold(0.0f64, |m, &d| m.max(d));
            let mut inverse: Vec<f32> =
                diag.iter().map(|&d| if d > 1e-14 * most { (1.0 / d) as f32 } else { 0.0 }).collect();
            let damp = self.damping(&a, &inverse);
            inverse.iter_mut().for_each(|v| *v = damp * *v);
            let (up, down) = Weights::between(above, &below);
            let matrix = Blocks { ptr: a.ptr.clone(), col: a.col.clone(),
                                  val: a.val.par_iter().map(|b| b.map(|c| c.map(|v| v as f32))).collect() };
            coarse.push(Coarse { matrix, inverse, up, down });
            last = Some((below, a, diag));
        }
        let mut direct = None;
        if let Some((below, a, diag)) = &last {
            let most = diag.iter().fold(0.0f64, |m, &d| m.max(d));
            // an island of cells joined to nothing leaves the coarsest matrix singular
            let lift: Vec<f64> =
                diag.iter().map(|&d| if d <= 1e-14 * most { 1.0 } else { 1e-8 * d }).collect();
            direct = Envelope::new(has, below, a, &lift);
            if direct.is_none() {
                return false;
            }
        }
        let e32 = e.iter().map(|&v| v as f32).collect();
        self.ready = Some(Ready { mesh, dof, free, e, e32, inverse, coarse, direct });
        true
    }

    /// `topopt._damping`: from the same start.
    fn damping(&self, a: &Blocks<f64, D>, inverse: &[f32]) -> f32 {
        let mut v = self.start[..inverse.len()].to_vec();
        let mut next = vec![0.0f64; v.len()];
        let mut largest = 1.0;
        for _ in 0..10 {
            a.times(&v, &mut next);
            next.iter_mut().zip(inverse).for_each(|(v, &i)| *v = i as f64 * *v);
            largest = long_dot(self.has, &next, &next).sqrt();
            if largest == 0.0 {
                largest = 1.0;
            }
            next.iter_mut().for_each(|v| *v /= largest);
            std::mem::swap(&mut v, &mut next);
        }
        (4.0 / (3.0 * 1.1 * largest)) as f32
    }

    /// out = K u on the finest grid, which is never assembled. *room*: M numbers a cell.
    fn times<T: Real>(&self, on: &Ready<D>, ke: &[[T; M]; M], e: &[T], u: &[T], room: &mut [T], out: &mut [T]) {
        room.par_chunks_mut(M * PIECE).zip(on.mesh.at.par_chunks(PIECE)).zip(e.par_chunks(PIECE))
            .for_each(|((room, at), e)| cells::<T, D, M>(self.has, at, e, ke, u, room));
        let room = &*room;
        out.par_chunks_mut(D * PIECE).enumerate().for_each(|(piece, out)| {
            for (k, y) in out.chunks_exact_mut(D).enumerate() {
                let node = piece * PIECE + k;
                let mut sum = [0.0f64; D];
                for &t in on.mesh.touching(node) {
                    let from = t as usize / 8 * M + t as usize % 8 * D;
                    let v = &room[from..from + D];
                    for d in 0..D {
                        sum[d] += v[d].wide();
                    }
                }
                for d in 0..D {
                    y[d] = T::of(if on.free[node * D + d] { sum[d] } else { 0.0 });
                }
            }
        });
    }

    /// One cycle of the multigrid from level *depth*, on b.
    fn cycle(&self, on: &Ready<D>, depth: usize, b: &[f32], room: &mut [f32]) -> Vec<f32> {
        if depth > 0 && depth == on.coarse.len() {
            return on.direct.as_ref().map_or_else(|| b.to_vec(), |d| d.solve::<D>(self.has, b));
        }
        let inverse = if depth == 0 { &on.inverse } else { &on.coarse[depth - 1].inverse };
        let times = |x: &[f32], room: &mut [f32], out: &mut [f32]| {
            if depth == 0 {
                self.times(on, &self.ke32, &on.e32, x, room, out);
            } else {
                on.coarse[depth - 1].matrix.times(x, out);
            }
            out.par_chunks_mut(RUN).zip(b.par_chunks(RUN)).for_each(|(o, b)| {
                o.iter_mut().zip(b).for_each(|(o, b)| *o = b - *o);
            });
        };
        let mut x: Vec<f32> = inverse.iter().zip(b).map(|(i, b)| i * b).collect();
        let Some(below) = on.coarse.get(depth) else { return x };
        let mut left = vec![0f32; b.len()];
        times(&x, room, &mut left);
        // depth 0 leaves held nodes out of both ways; `left` is already 0 there
        if depth == 0 {
            left.iter_mut().zip(&on.free).filter(|(_, &f)| !f).for_each(|(l, _)| *l = 0.0);
        }
        let mut down = vec![0f32; below.inverse.len()];
        below.down.times::<D>(&left, &mut down);
        let found = self.cycle(on, depth + 1, &down, room);
        below.up.times::<D>(&found, &mut left);
        for i in 0..x.len() {
            if depth > 0 || on.free[i] {
                x[i] += left[i];
            }
        }
        times(&x, room, &mut left);
        x.par_chunks_mut(RUN).zip(inverse.par_chunks(RUN)).zip(left.par_chunks(RUN)).for_each(|((x, i), l)| {
            for k in 0..x.len() {
                x[k] += i[k] * l[k];
            }
        });
        x
    }

    /// (iterations, converged); *u* over the whole grid.
    fn solve(&self, on: &Ready<D>, f: &[f64], guess: Option<&[f64]>, rtol: f64, most: usize, u: &mut [f64]) -> (usize, bool) {
        let has = self.has;
        let take = |from: &[f64]| -> Vec<f64> {
            on.dof.iter().zip(&on.free).map(|(&i, &free)| if free { from[i as usize] } else { 0.0 }).collect()
        };
        let norm = |v: &[f64]| long_dot(has, v, v).sqrt();
        let b = take(f);
        let size = norm(&b);
        let mut x = guess.map_or_else(|| vec![0.0; b.len()], take);
        let cells = on.mesh.at.len() * M;
        let (mut room, mut room32) = (vec![0.0f64; cells], vec![0f32; cells]);
        let (mut q, mut p) = (vec![0.0f64; b.len()], Vec::new());
        self.times(on, &self.ke, &on.e, &x, &mut room, &mut q);
        let mut r: Vec<f64> = b.iter().zip(&q).map(|(b, q)| b - q).collect();
        if norm(&r) > size {
            x.fill(0.0);
            r = b;
        }
        let (mut rz, mut count, mut left) = (1.0, 0, norm(&r));
        while left > rtol * size && count < most {
            let r32: Vec<f32> = r.iter().map(|&v| v as f32).collect();
            let z: Vec<f64> = self.cycle(on, 0, &r32, &mut room32).iter().map(|&v| v as f64).collect();
            let new = long_dot(has, &r, &z);
            if count == 0 {
                p = z;
            } else {
                let by = new / rz;
                p.iter_mut().zip(&z).for_each(|(p, z)| *p = z + by * *p);
            }
            rz = new;
            self.times(on, &self.ke, &on.e, &p, &mut room, &mut q);
            let a = rz / long_dot(has, &p, &q);
            x.par_chunks_mut(RUN).zip(p.par_chunks(RUN)).for_each(|(x, p)| {
                x.iter_mut().zip(p).for_each(|(x, p)| *x += a * p);
            });
            r.par_chunks_mut(RUN).zip(q.par_chunks(RUN)).for_each(|(r, q)| {
                r.iter_mut().zip(q).for_each(|(r, q)| *r -= a * q);
            });
            left = norm(&r);
            count += 1;
        }
        u.fill(0.0);
        for (&i, x) in on.dof.iter().zip(&x) {
            u[i as usize] = *x;
        }
        (count, left <= rtol * size)
    }
}

// ── the C interface ─────────────────────────────────────────────────────────

/// A solver for an elastic problem (three unknowns a node) or for heat (one).
pub enum Handle {
    Elastic(Box<Solver<3, 24>>),
    Heat(Box<Solver<1, 8>>),
}

macro_rules! each {
    ($handle:expr, $s:ident => $do:expr) => {
        match $handle {
            Handle::Elastic($s) => $do,
            Handle::Heat($s) => $do,
        }
    };
}

/// A solver, or null. *ke*: the element matrix (8 dofs)^2; *held*: a byte per dof of the
/// grid; *top*: the largest Jacobi eigenvalue of a cell; *start*: where the power iteration
/// starts, at least a number per dof of the grid of cells twice the size.
///
/// # Safety
/// Each pointer is to as many numbers as its length says; *n* and *ke* as above.
#[no_mangle]
pub unsafe extern "C" fn topopt_new(
    n: *const u64, dofs: u64, ke: *const f64, held: *const u8, held_len: u64, top: f64,
    start: *const f64, start_len: u64,
) -> *mut Handle {
    let made = catch_unwind(AssertUnwindSafe(|| {
        if n.is_null() || ke.is_null() || held.is_null() || start.is_null() {
            return None;
        }
        let n: [usize; 3] = std::array::from_fn(|k| *n.add(k) as usize);
        let nodes = |n: [usize; 3]| n.iter().try_fold(1usize, |a, &k| a.checked_mul(k.checked_add(1)?));
        let dofs = dofs as usize;
        if n.contains(&0) || !(dofs == 1 || dofs == 3) {
            return None;
        }
        // numbers of cells, nodes and corners are kept in 32 bits
        let size = nodes(n)?.checked_mul(dofs)?;
        if size != held_len as usize || nodes(n)?.checked_mul(8)? >= NONE as usize
            || (start_len as usize) < nodes(n.map(|k| k / 2))? * dofs {
            return None;
        }
        pool()?;
        let held = std::slice::from_raw_parts(held, size);
        let start = std::slice::from_raw_parts(start, start_len as usize);
        let ke = std::slice::from_raw_parts(ke, 64 * dofs * dofs);
        Some(Box::into_raw(Box::new(if dofs == 3 {
            Handle::Elastic(Box::new(Solver::new(n, ke, held, top, start)))
        } else {
            Handle::Heat(Box::new(Solver::new(n, ke, held, top, start)))
        })))
    }));
    made.ok().flatten().unwrap_or(std::ptr::null_mut())
}

/// 0 when ready to solve. *e*, *active*: a number and a byte per cell of the grid.
///
/// # Safety
/// *handle* is from `topopt_new`, and nothing else uses it during the call.
#[no_mangle]
pub unsafe extern "C" fn topopt_setup(handle: *mut Handle, e: *const f64, active: *const u8, cells: u64) -> i32 {
    let done = catch_unwind(AssertUnwindSafe(|| {
        let handle = handle.as_mut()?;
        let (cells, pool) = (cells as usize, pool()?);
        if e.is_null() || active.is_null() || cells != each!(&*handle, s => s.n.iter().product::<usize>()) {
            return None;
        }
        let e = std::slice::from_raw_parts(e, cells);
        let active = std::slice::from_raw_parts(active, cells);
        pool.install(|| each!(handle, s => s.setup(e, active))).then_some(())
    }));
    if matches!(done, Ok(Some(()))) { 0 } else { -1 }
}

/// 1 converged, 0 not, -1 no answer. *guess* may be null. *f*, *guess*, *u*: a number per
/// dof of the grid. Several solves may run at once on one handle.
///
/// # Safety
/// *handle* is from `topopt_new` and set up; the pointers are to *size* numbers.
#[no_mangle]
pub unsafe extern "C" fn topopt_solve(
    handle: *const Handle, f: *const f64, guess: *const f64, size: u64, rtol: f64, most: u64,
    u: *mut f64, count: *mut u64,
) -> i32 {
    let done = catch_unwind(AssertUnwindSafe(|| {
        let handle = handle.as_ref()?;
        let (size, pool) = (size as usize, pool()?);
        if f.is_null() || u.is_null() || count.is_null() || size != each!(handle, s => s.held.len()) {
            return None;
        }
        let f = std::slice::from_raw_parts(f, size);
        let guess = (!guess.is_null()).then(|| std::slice::from_raw_parts(guess, size));
        let u = std::slice::from_raw_parts_mut(u, size);
        let (its, good) = pool.install(|| {
            each!(handle, s => Some(s.solve(s.ready.as_ref()?, f, guess, rtol, most as usize, u)))
        })?;
        *count = its as u64;
        Some(good)
    }));
    done.ok().flatten().map_or(-1, i32::from)
}

/// # Safety
/// *handle* is from `topopt_new` (or null) and is not used again.
#[no_mangle]
pub unsafe extern "C" fn topopt_free(handle: *mut Handle) {
    if !handle.is_null() {
        let _ = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(handle))));
    }
}

/// y = A x for a matrix by rows, each row's sum in the order it is kept. 0 when done.
///
/// # Safety
/// *indptr* is to rows + 1 numbers, *indices* and *data* to *stored*, *x* to *cols*, *y* to *rows*.
#[no_mangle]
pub unsafe extern "C" fn topopt_matvec(
    rows: u64, cols: u64, stored: u64, indptr: *const i32, indices: *const i32, data: *const f64,
    x: *const f64, y: *mut f64,
) -> i32 {
    let done = catch_unwind(AssertUnwindSafe(|| {
        if indptr.is_null() || indices.is_null() || data.is_null() || x.is_null() || y.is_null() {
            return None;
        }
        let (rows, stored) = (rows as usize, stored as usize);
        let indptr = std::slice::from_raw_parts(indptr, rows + 1);
        let indices = std::slice::from_raw_parts(indices, stored);
        let data = std::slice::from_raw_parts(data, stored);
        let x = std::slice::from_raw_parts(x, cols as usize);
        let y = std::slice::from_raw_parts_mut(y, rows);
        pool()?.install(|| {
            y.par_chunks_mut(2048).enumerate().for_each(|(piece, y)| {
                for (k, y) in y.iter_mut().enumerate() {
                    let row = piece * 2048 + k;
                    let at = indptr[row] as usize..indptr[row + 1] as usize;
                    let mut sum = 0.0;
                    for (&c, &v) in indices[at.clone()].iter().zip(&data[at]) {
                        sum += v * x[c as usize];
                    }
                    *y = sum;
                }
            });
        });
        Some(())
    }));
    if matches!(done, Ok(Some(()))) { 0 } else { -1 }
}
