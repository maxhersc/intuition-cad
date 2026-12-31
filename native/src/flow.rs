//! The flow solver's hot loops (`kernel/athena_kernel/voxel_flow.py`): the momentum balances with
//! their sweeps, and the sparse products and multigrid legs of the pressure and heat equations.
//!
//! Every number is made by the same operations in the same order as numpy makes it, so the answer
//! is the same to the last bit, on any number of threads: nothing is summed across threads. The
//! caller (`_momentum`, `_Legs`) checks every array's shape, type and layout before it comes here.
//! No panic crosses the interface: a function answers 0, or 1 when it could not run.

use rayon::prelude::*;
use rayon::{ThreadPool, ThreadPoolBuilder};
use std::collections::HashMap;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{Arc, Mutex, OnceLock};

/// Fewer rows or cells than this are not worth waking other threads for.
const ALONE: usize = 6_000;
/// Rows of a sparse product handed out at a time.
const ROWS: usize = 4_096;

fn pool(threads: usize) -> Option<Arc<ThreadPool>> {
    static POOLS: OnceLock<Mutex<HashMap<usize, Arc<ThreadPool>>>> = OnceLock::new();
    let mut pools = POOLS.get_or_init(Default::default).lock().ok()?;
    if let Some(p) = pools.get(&threads) {
        return Some(p.clone());
    }
    let made = Arc::new(ThreadPoolBuilder::new().num_threads(threads).build().ok()?);
    pools.insert(threads, made.clone());
    Some(made)
}

/// Runs *work*, told whether it may use other threads.
fn guarded(threads: usize, size: usize, work: impl FnOnce(bool) + Send) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if threads > 1 && size >= ALONE {
            if let Some(p) = pool(threads) {
                p.install(|| work(true));
                return;
            }
        }
        work(false)
    }))
    .map_or(1, |_| 0)
}

/// A pointer the threads share; each writes only the part that is its own.
#[derive(Clone, Copy)]
struct Shared<T>(*mut T);
unsafe impl<T> Send for Shared<T> {}
unsafe impl<T> Sync for Shared<T> {}

impl<T> Shared<T> {
    unsafe fn part<'a>(self, from: usize, len: usize) -> &'a mut [T] {
        std::slice::from_raw_parts_mut(self.0.add(from), len)
    }
}

unsafe fn read<'a, T>(p: *const T, len: usize) -> &'a [T] {
    std::slice::from_raw_parts(p, len)
}

// ── sparse products and the multigrid legs ──────────────────────────────────

/// Rows of a matrix worked on together.
const SIDE: usize = 4;
/// Rows of one sweep done before the next one follows, so that both find them in the cache.
const TILE: usize = 512;

/// A sparse matrix: scipy's compressed rows, and the same again by fours. Four rows that lie side
/// by side in the grid have their neighbours side by side too, so such a slice is a few lots of
/// four numbers, each with the first one's column. A row that lacks a neighbour the others have
/// holds a 0 there, which leaves its sum as it was; every row's terms keep scipy's order. A slice
/// that cannot be so (`slot` says none) is done row by row.
pub struct Matrix {
    cols: usize,
    start: Vec<usize>,
    col: Vec<u32>,
    val: Vec<f64>,
    slot: Vec<usize>,
    base: Vec<u32>,
    by_four: Vec<[f64; SIDE]>,
    /// The farthest a row reads from its own place.
    reach: usize,
}

impl Matrix {
    fn new(cols: usize, start: &[i32], col: &[i32], val: &[f64]) -> Option<Self> {
        let n = start.len() - 1;
        if start[0] != 0 || start.windows(2).any(|w| w[1] < w[0]) || start[n] as usize != col.len()
            || col.iter().any(|&c| c < 0 || c as usize >= cols)
        {
            return None;
        }
        let mut a = Matrix {
            cols,
            start: start.iter().map(|&i| i as usize).collect(),
            col: col.iter().map(|&c| c as u32).collect(),
            val: val.to_vec(),
            slot: vec![0],
            base: Vec::new(),
            by_four: Vec::new(),
            reach: 0,
        };
        for i in 0..n {
            for &c in &a.col[a.start[i]..a.start[i + 1]] {
                a.reach = a.reach.max((c as usize).abs_diff(i));
            }
        }
        for first in (0..n / SIDE * SIDE).step_by(SIDE) {
            if let Some(places) = a.places(first) {
                for (k, &place) in places.iter().enumerate() {
                    let mut four = [0.0; SIDE];
                    for (j, v) in four.iter_mut().enumerate() {
                        let row = a.start[first + j]..a.start[first + j + 1];
                        // the k-th of a row that has every place, else the one that is there
                        let at = if row.len() == places.len() {
                            Some(row.start + k)
                        } else {
                            row.clone().find(|&e| a.col[e] as i64 - (first + j) as i64 == place)
                        };
                        if let Some(e) = at {
                            *v = a.val[e];
                        }
                    }
                    a.base.push((first as i64 + place) as u32);
                    a.by_four.push(four);
                }
            }
            a.slot.push(a.base.len());
        }
        Some(a)
    }

    /// Where the four rows from *first* have their neighbours, counted from each row's own place,
    /// in the order each row adds them; None where there is no one such order.
    fn places(&self, first: usize) -> Option<Vec<i64>> {
        let rows: [Vec<i64>; SIDE] = std::array::from_fn(|j| {
            let i = first + j;
            self.col[self.start[i]..self.start[i + 1]].iter().map(|&c| c as i64 - i as i64).collect()
        });
        let mut all = rows[0].clone();
        if rows.iter().any(|r| *r != all) {
            if rows.iter().any(|r| r.windows(2).any(|w| w[1] <= w[0])) {
                return None;
            }
            all = rows.concat();
            all.sort_unstable();
            all.dedup();
        }
        let fits = |&p: &i64| first as i64 + p >= 0 && first as i64 + p + SIDE as i64 <= self.cols as i64;
        let most = 2 * rows.iter().map(Vec::len).max().unwrap_or(0);
        (!all.is_empty() && all.len() <= most && all.iter().all(fits)).then_some(all)
    }

    fn rows(&self) -> usize {
        self.start.len() - 1
    }

    /// out[i - from] = what(i, row i times x) for the rows *from* (a multiple of four) to *to*.
    #[inline(always)]
    fn each(&self, from: usize, to: usize, x: &[f64], out: &mut [f64], what: impl Fn(usize, f64) -> f64) {
        assert!(from % SIDE == 0 && to <= self.rows() && x.len() == self.cols && out.len() == to - from);
        let alone = |i: usize| {
            let mut sum = 0.0;
            for (v, c) in self.val[self.start[i]..self.start[i + 1]].iter().zip(&self.col[self.start[i]..]) {
                // SAFETY: `new` found every column below `cols`, which is x's length
                sum += v * unsafe { x.get_unchecked(*c as usize) };
            }
            sum
        };
        let mut i = from;
        while i < to {
            let k = i / SIDE;
            if i + SIDE <= to && self.slot[k + 1] > self.slot[k] {
                let slots = self.slot[k]..self.slot[k + 1];
                let mut sum = [0.0; SIDE];
                for (v, &b) in self.by_four[slots.clone()].iter().zip(&self.base[slots]) {
                    // SAFETY: `places` kept only bases with four numbers of x after them
                    let four = unsafe { x.get_unchecked(b as usize..b as usize + SIDE) };
                    for j in 0..SIDE {
                        sum[j] += v[j] * four[j];
                    }
                }
                for (j, o) in out[i - from..i - from + SIDE].iter_mut().enumerate() {
                    *o = what(i + j, sum[j]);
                }
                i += SIDE;
            } else {
                let end = (i + SIDE).min(to);
                for i in i..end {
                    out[i - from] = what(i, alone(i));
                }
                i = end;
            }
        }
    }
}

/// What a row's product becomes.
#[derive(Clone, Copy)]
enum Make<'a> {
    Product,
    /// b - A x
    Left(&'a [f64]),
    /// x + w (b - A x), a damped sweep
    Sweep(&'a [f64], &'a [f64]),
}

#[inline(always)]
fn make_plain(a: &Matrix, from: usize, to: usize, x: &[f64], out: &mut [f64], make: Make) {
    match make {
        Make::Product => a.each(from, to, x, out, |_, s| s),
        Make::Left(b) => a.each(from, to, x, out, |i, s| b[i] - s),
        Make::Sweep(w, b) => a.each(from, to, x, out, |i, s| x[i] + w[i] * (b[i] - s)),
    }
}

fn make(a: &Matrix, from: usize, to: usize, x: &[f64], out: &mut [f64], make: Make) {
    #[cfg(target_arch = "x86_64")]
    if std::arch::is_x86_feature_detected!("avx2") {
        // SAFETY: the processor has it
        return unsafe { wide::make(a, from, to, x, out, make) };
    }
    make_plain(a, from, to, x, out, make)
}

/// out[i] = f(i), side by side where *many*.
fn fill(many: bool, out: &mut [f64], f: impl Fn(usize) -> f64 + Sync) {
    if many && out.len() >= ALONE {
        out.par_chunks_mut(ROWS).enumerate().for_each(|(k, part)| {
            for (j, o) in part.iter_mut().enumerate() {
                *o = f(k * ROWS + j);
            }
        });
    } else {
        for (i, o) in out.iter_mut().enumerate() {
            *o = f(i);
        }
    }
}

/// *y* made of *x*, and *z* of *y*, in one walk over the matrix: the second follows the first as
/// closely as the rows it reads allow. In parts, each part's thread does what it can by itself
/// and the rows that read across a border are done after.
fn twice(parts: usize, a: &Matrix, x: &[f64], y: &mut [f64], first: Make, z: &mut [f64], second: Make) {
    let n = a.rows();
    let far = a.reach.next_multiple_of(SIDE);
    let parts = if n < ALONE { 1 } else { parts.min(n / (2 * far + TILE)).max(1) };
    let cut = |k: usize| if k == parts { n } else { n * k / parts / SIDE * SIDE };
    let (y, z) = (Shared(y.as_mut_ptr()), Shared(z.as_mut_ptr()));
    // SAFETY: rows of y are written once each, by the part they are in, and read by it alone
    // until every part is done; rows of z likewise, here or between two parts
    let part = |k: usize| unsafe {
        let (y, z) = (y, z);
        let (from, to) = (cut(k), cut(k + 1));
        let begin = if k == 0 { 0 } else { from + far };
        let end = if k + 1 == parts { n } else { to - far };
        let (mut at, mut after) = (from, begin);
        while at < to {
            let next = (at + TILE).min(to);
            make(a, at, next, x, y.part(at, next - at), first);
            at = next;
            let upto = if at == n { n } else { (at.saturating_sub(far) / SIDE * SIDE).min(end) };
            if upto > after {
                make(a, after, upto, read(y.0, n), z.part(after, upto - after), second);
                after = upto;
            }
        }
    };
    if parts == 1 {
        return part(0);
    }
    (0..parts).into_par_iter().with_max_len(1).for_each(part);
    (1..parts).into_par_iter().with_max_len(1).for_each(|k| unsafe {
        let (y, z) = (y, z);
        let (from, to) = (cut(k) - far, cut(k) + far);
        make(a, from, to, read(y.0, n), z.part(from, to - from), second);
    });
}

/// A matrix of *n* rows and *m* columns kept for the calls below, or null: scipy's `indptr`,
/// `indices` and `data`, copied.
/// # Safety
/// `start` holds n + 1 numbers, `col` and `val` *many*.
#[no_mangle]
pub unsafe extern "C" fn flow_matrix(
    n: usize, m: usize, many: usize, start: *const i32, col: *const i32, val: *const f64,
) -> *mut Matrix {
    let made = catch_unwind(|| Matrix::new(m, read(start, n + 1), read(col, many), read(val, many)));
    made.ok().flatten().map_or(std::ptr::null_mut(), |a| Box::into_raw(Box::new(a)))
}

/// # Safety
/// `a` came from `flow_matrix` and is not used again.
#[no_mangle]
pub unsafe extern "C" fn flow_matrix_free(a: *mut Matrix) {
    if !a.is_null() {
        let _ = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(a))));
    }
}

/// y = A x.
/// # Safety
/// `a` came from `flow_matrix`; x holds as many numbers as it has columns, y as it has rows.
#[no_mangle]
pub unsafe extern "C" fn flow_product(threads: usize, a: *const Matrix, x: *const f64, y: *mut f64) -> i32 {
    let a = &*a;
    let n = a.rows();
    let (x, y) = (read(x, a.cols), Shared(y).part(0, n));
    guarded(threads, n, |many| {
        if many {
            y.par_chunks_mut(ROWS).enumerate().for_each(|(k, part)| {
                make(a, k * ROWS, k * ROWS + part.len(), x, part, Make::Product);
            });
        } else {
            make(a, 0, n, x, y, Make::Product);
        }
    })
}

/// One level of `voxel_flow._Aggregates`: its matrix (n rows), the sweeps' weights, which of the
/// next level's m cells each cell is in, and those cells' members. `b`, `x` and `y`: room for n.
#[repr(C)]
pub struct Level {
    n: usize,
    m: usize,
    matrix: *const Matrix,
    weight: *const f64,
    group: *const i32,
    first: *const i32,
    member: *const i32,
    b: *mut f64,
    x: *mut f64,
    y: *mut f64,
}
unsafe impl Send for Level {}
unsafe impl Sync for Level {}

/// From the finest level's `b` down: two sweeps on each level, and what is left goes to the next
/// one's `b`; the last one's to *coarse*.
/// # Safety
/// As `Level` says; `levels` holds *many* of them, `coarse` the last one's m.
#[no_mangle]
pub unsafe extern "C" fn flow_down(
    threads: usize, levels: *const Level, many: usize, room: *mut f64, coarse: *mut f64,
) -> i32 {
    let levels = read(levels, many);
    let (coarse, room) = (Shared(coarse), Shared(room));
    guarded(threads, levels[0].n, move |many| {
        let (coarse, room) = (coarse, room);
        for (k, l) in levels.iter().enumerate() {
            let (a, n) = (&*l.matrix, l.n);
            let (b, w) = (read(l.b, n), read(l.weight, n));
            let (x, y, left) = (Shared(l.x).part(0, n), Shared(l.y).part(0, n), room.part(0, n));
            fill(many, y, |i| w[i] * b[i]);
            twice(if many { threads } else { 1 }, a, y, x, Make::Sweep(w, b), left, Make::Left(b));
            let (first, member) = (read(l.first, l.m + 1), read(l.member, n));
            let next = if k + 1 < levels.len() { Shared(levels[k + 1].b) } else { coarse };
            fill(many, next.part(0, l.m), |i| {
                let mut sum = 0.0;
                for c in &member[first[i] as usize..first[i + 1] as usize] {
                    sum += left[*c as usize];
                }
                sum
            });
        }
    })
}

/// And back up from the coarsest level's answer, two sweeps on each; the finest level's `x` is
/// the answer.
/// # Safety
/// As `flow_down`, after it.
#[no_mangle]
pub unsafe extern "C" fn flow_up(
    threads: usize, levels: *const Level, many: usize, room: *mut f64, coarse: *const f64,
) -> i32 {
    let levels = read(levels, many);
    let (coarse, room) = (Shared(coarse as *mut f64), Shared(room));
    guarded(threads, levels[0].n, move |many| {
        let (coarse, room) = (coarse, room);
        for (k, l) in levels.iter().enumerate().rev() {
            let (a, n) = (&*l.matrix, l.n);
            let (b, w, group) = (read(l.b, n), read(l.weight, n), read(l.group, n));
            let (x, y, from) = (Shared(l.x).part(0, n), Shared(l.y).part(0, n), room.part(0, n));
            let next: &[f64] =
                if k + 1 < levels.len() { Shared(levels[k + 1].x).part(0, l.m) } else { coarse.part(0, l.m) };
            fill(many, from, |i| x[i] + 1.6 * (0.0 + next[group[i] as usize]));
            twice(if many { threads } else { 1 }, a, from, y, Make::Sweep(w, b), x, Make::Sweep(w, b));
        }
    })
}

// ── the momentum balances ───────────────────────────────────────────────────

/// What `Solver._momentum` reads, for the velocity along axis `axis`. Arrays are in C order: "cell"
/// ones n[0] x n[1] x n[2], "face" ones with one more along their own axis. A pointer said to be
/// possibly null is a term the case does not have.
#[repr(C)]
pub struct Balance {
    axis: usize,
    n: [usize; 3],
    sweeps: usize,
    dt: f64,
    /// Buoyancy: gravity along the axis times the expansion, and the room's temperature.
    lift: f64,
    room: f64,
    width: [*const f64; 3],
    gap: [*const f64; 3],
    u: [*const f64; 3],
    shear: [*const f64; 3],
    grip: [*const f64; 3],
    touch: [*const i8; 3],
    /// The walls' speed along the axis, per cell; null.
    pull: [*const f64; 3],
    /// The whole viscosity, per cell.
    nu: *const f64,
    p: *const f64,
    /// Null: no buoyancy.
    temp: *const f64,
    /// The cells' loss along the axis; null.
    loss: *const f64,
    active: *const u8,
    /// Per face; null: 1.
    pace: *const f64,
    /// Room for nine times the padded velocity (n + 2 along each axis, n + 1 along its own).
    room_for: *mut f64,
    /// The new velocity.
    out: *mut f64,
}
unsafe impl Send for Balance {}
unsafe impl Sync for Balance {}

fn strides(n: [usize; 3]) -> [usize; 3] {
    [n[1] * n[2], n[2], 1]
}

/// numpy's maximum(x, 0).
#[inline(always)]
fn above(x: f64) -> f64 {
    if x <= 0.0 { 0.0 } else { x }
}

/// `Solver._lean` at a point *f1* between *f0* and *f2*, *h0* and *h1* from them.
#[inline(always)]
fn lean(f0: f64, f1: f64, f2: f64, h0: f64, h1: f64, half: f64) -> f64 {
    let (a, b) = ((f1 - f0) / h0, (f2 - f1) / h1);
    let both = a * b;
    if both > 0.0 { 2.0 * both / (a + b) * half } else { 0.0 }
}

/// The second-order part a flow *q* carries past a point, from the leans either side.
#[inline(always)]
fn carried(q: f64, before: f64, after: f64) -> f64 {
    if q > 0.0 { q * before } else { -q * after }
}

/// Buffers as long as a line along z.
struct Lines {
    each: usize,
    room: Vec<f64>,
}
const LINES: usize = 17;

/// What `Balance::assemble` keeps from one plane to the next.
struct Bench {
    /// The velocity's leans along x at three planes in turn, and which those are.
    along_x: [Vec<f64>; 3],
    held: [usize; 3],
    /// Along y and z (1 and 2), at the plane worked on.
    inside: [Vec<f64>; 3],
    lines: Lines,
}

impl Lines {
    fn new(each: usize, many: usize) -> Self {
        Lines { each, room: vec![0.0; each * many] }
    }
    fn take<const K: usize>(&mut self) -> [&mut [f64]; K] {
        let mut parts = self.room.chunks_exact_mut(self.each);
        std::array::from_fn(|_| parts.next().expect("as many lines as were asked for"))
    }
}

impl Balance {
    /// How many of the velocity's faces along each axis.
    fn faces(&self) -> [usize; 3] {
        let mut m = self.n;
        m[self.axis] += 1;
        m
    }
    fn padded(&self) -> [usize; 3] {
        std::array::from_fn(|x| if x == self.axis { self.n[x] + 1 } else { self.n[x] + 2 })
    }

    fn bench(&self) -> Bench {
        let m = self.faces();
        let plane = || std::array::from_fn(|_| vec![0.0; m[1] * m[2]]);
        Bench { along_x: plane(), held: [usize::MAX; 3], inside: plane(), lines: Lines::new(self.n[2] + 2, LINES) }
    }

    /// The leans along axis *d* of the velocity's plane *x*, `out` a plane of faces.
    #[inline(always)]
    unsafe fn leans(&self, d: usize, x: usize, out: &mut [f64]) {
        let m = self.faces();
        let s = strides(m);
        let u = read(self.u[self.axis], m[0] * s[0]);
        let w = read(self.width[d], self.n[d]);
        let own = d == self.axis;
        // from point k - 1 to point k
        let apart = |k: usize| if own { w[k - 1] } else { *self.gap[d].add(k) };
        let half = |k: usize| if own { 1.0 } else { w[k] / 2.0 };
        out.fill(0.0);
        if m[d] < 3 {
            return;
        }
        let z = m[2];
        for y in 0..m[1] {
            let k = [x, y][d.min(1)];
            if d < 2 && (k == 0 || k == m[d] - 1) {
                continue;
            }
            let at = x * s[0] + y * z;
            let line = &mut out[y * z..(y + 1) * z];
            if d == 2 {
                let f = &u[at..at + z];
                for j in 1..z - 1 {
                    line[j] = lean(f[j - 1], f[j], f[j + 1], apart(j), apart(j + 1), half(j));
                }
            } else {
                let (f0, f1, f2) = (&u[at - s[d]..][..z], &u[at..][..z], &u[at + s[d]..][..z]);
                let (h0, h1, by) = (apart(k), apart(k + 1), half(k));
                for j in 0..z {
                    line[j] = lean(f0[j], f1[j], f2[j], h0, h1, by);
                }
            }
        }
    }

    /// The balances of the faces in the padded plane *px*: the six coefficients and what is
    /// fixed, each a padded array in `room_for`.
    #[inline(always)]
    unsafe fn assemble(&self, px: usize, bench: &mut Bench) {
        let (a, n) = (self.axis, self.n);
        let (m, pad) = (self.faces(), self.padded());
        let (sf, sc, sp) = (strides(m), strides(n), strides(pad));
        let whole = pad[0] * sp[0];
        let cells = n[0] * sc[0];
        let others: [usize; 2] = [if a == 0 { 1 } else { 0 }, if a == 2 { 1 } else { 2 }];
        // where a line starts along z, and how long it is
        let (z0, len) = if a == 2 { (1, n[2] - 1) } else { (0, n[2]) };
        let shift = |d: usize| if d == a { 0 } else { 1 };
        let u = read(self.u[a], m[0] * sf[0]);
        let nu = read(self.nu, cells);
        let p = read(self.p, cells);
        let active = read(self.active, m[0] * sf[0]);
        let width: [&[f64]; 3] = std::array::from_fn(|d| read(self.width[d], n[d]));
        let gap: [&[f64]; 3] = std::array::from_fn(|d| read(self.gap[d], n[d] + 1));

        let Bench { along_x, held, inside, lines } = bench;
        let [part0, part1, g0, wm, wp, rest, total, q_lo, q_hi, d_lo, d_hi, e_lo, e_hi, wide, live, steps, spare] =
            lines.take::<LINES>();

        {
            let x = px - shift(0);
            for k in [x.wrapping_sub(1), x, x + 1] {
                if k < m[0] && held[k % 3] != k {
                    self.leans(0, k, &mut along_x[k % 3]);
                    held[k % 3] = k;
                }
            }
            self.leans(1, x, &mut inside[1]);
            self.leans(2, x, &mut inside[2]);
            for py in 1..pad[1] - 1 {
                let y = py - shift(1);
                let at = [x, y];
                let f = x * sf[0] + y * sf[1] + z0; // this line in the velocity's faces
                let c = x * sc[0] + y * sc[1] + z0; // and in cells: the one after each face
                let back = c.wrapping_sub(sc[a]); // the one before it
                let out = px * sp[0] + py * sp[1] + 1;
                let l = y * m[2] + z0; // and in a plane of leans
                for j in 0..len {
                    let i = if a == 2 { z0 + j } else { at[a.min(1)] };
                    wm[j] = width[a][i - 1];
                    wp[j] = width[a][i];
                    g0[j] = gap[a][i];
                }
                for j in 0..len {
                    part0[j] = wm[j] / (2.0 * g0[j]);
                    part1[j] = wp[j] / (2.0 * g0[j]);
                }
                let coef: [Shared<f64>; 7] = std::array::from_fn(|k| Shared(self.room_for.add(k * whole + out)));

                // along its own axis: the faces of its balance are the cells' centres
                {
                    let s = sf[a];
                    let (u0, u1, u2) = (&u[f - s..][..len], &u[f..][..len], &u[f + s..][..len]);
                    let (v0, v1) = (&nu[back..][..len], &nu[c..][..len]);
                    let (l0, l1, l2) = match a {
                        0 => (&along_x[(x - 1) % 3][l..][..len], &along_x[x % 3][l..][..len], &along_x[(x + 1) % 3][l..][..len]),
                        _ => (&inside[a][l - s..][..len], &inside[a][l..][..len], &inside[a][l + s..][..len]),
                    };
                    let (hi, lo) = (coef[0].part(0, len), coef[1].part(0, len));
                    for j in 0..len {
                        let (q0, q1) = (0.5 * (u0[j] + u1[j]), 0.5 * (u1[j] + u2[j]));
                        hi[j] = (v1[j] / wp[j] + above(-q1)) / g0[j];
                        lo[j] = (v0[j] / wm[j] + above(q0)) / g0[j];
                        total[j] = hi[j] + lo[j];
                        let e0 = carried(q0, l0[j], l1[j]) * (wm[j] / 2.0);
                        let e1 = carried(q1, l1[j], l2[j]) * (wp[j] / 2.0);
                        rest[j] = -(e1 - e0) / g0[j];
                    }
                }

                for (k, &t) in others.iter().enumerate() {
                    let mut faces = n;
                    faces[t] += 1;
                    let st = strides(faces);
                    let on_edges = |from: *const f64, lo: &mut [f64], hi: &mut [f64]| {
                        let v = read(from, faces[0] * st[0]);
                        let i = x * st[0] + y * st[1] + z0;
                        let one = |i: usize, out: &mut [f64]| {
                            let (v0, v1) = (&v[i - st[a]..][..len], &v[i..][..len]);
                            for j in 0..len {
                                out[j] = part0[j] * v0[j] + part1[j] * v1[j];
                            }
                        };
                        one(i, lo);
                        one(i + st[t], hi);
                    };
                    on_edges(self.u[t], q_lo, q_hi);
                    on_edges(self.shear[t], d_lo, d_hi);
                    if t == 2 {
                        wide[..len].copy_from_slice(&width[2][z0..z0 + len]);
                    } else {
                        wide[..len].fill(width[t][at[t]]);
                    }
                    let (hi, lo) = (coef[2 + 2 * k].part(0, len), coef[3 + 2 * k].part(0, len));
                    for j in 0..len {
                        hi[j] = (d_hi[j] + above(-q_hi[j])) / wide[j];
                        lo[j] = (d_lo[j] + above(q_lo[j])) / wide[j];
                        total[j] = total[j] + hi[j] + lo[j];
                    }
                    let grip = read(self.grip[t], cells);
                    let (g_0, g_1) = (&grip[back..][..len], &grip[c..][..len]);
                    let touch = read(self.touch[t], cells);
                    let (t0, t1) = (&touch[back..][..len], &touch[c..][..len]);
                    for j in 0..len {
                        total[j] += part0[j] * (g_0[j] * t0[j] as f64) + part1[j] * (g_1[j] * t1[j] as f64);
                    }
                    if !self.pull[t].is_null() {
                        let pull = read(self.pull[t], cells);
                        let (p0, p1) = (&pull[back..][..len], &pull[c..][..len]);
                        for j in 0..len {
                            rest[j] += part0[j] * (g_0[j] * p0[j]) + part1[j] * (g_1[j] * p1[j]);
                        }
                    }
                    if n[t] > 2 {
                        e_lo[..len].fill(0.0);
                        e_hi[..len].fill(0.0);
                        if t == 2 {
                            let line = &inside[2][l..][..len];
                            for j in 0..len - 1 {
                                e_hi[j] = carried(q_hi[j], line[j], line[j + 1]);
                            }
                            for j in 1..len {
                                e_lo[j] = carried(q_lo[j], line[j - 1], line[j]);
                            }
                        } else {
                            let i = at[t];
                            let near = |by: usize| -> &[f64] {
                                if t == 0 { &along_x[(x + by - 1) % 3][l..][..len] } else { &inside[1][l + by * m[2] - m[2]..][..len] }
                            };
                            if i + 1 < n[t] {
                                let (l1, l2) = (near(1), near(2));
                                for j in 0..len {
                                    e_hi[j] = carried(q_hi[j], l1[j], l2[j]);
                                }
                            }
                            if i > 0 {
                                let (l0, l1) = (near(0), near(1));
                                for j in 0..len {
                                    e_lo[j] = carried(q_lo[j], l0[j], l1[j]);
                                }
                            }
                        }
                        for j in 0..len {
                            rest[j] -= (0.0 + e_hi[j] - e_lo[j]) / wide[j];
                        }
                    }
                }

                {
                    let (p0, p1) = (&p[back..][..len], &p[c..][..len]);
                    for j in 0..len {
                        rest[j] -= (p1[j] - p0[j]) / g0[j];
                    }
                }
                if !self.temp.is_null() {
                    let temp = read(self.temp, cells);
                    let (t0, t1) = (&temp[back..][..len], &temp[c..][..len]);
                    for j in 0..len {
                        let (w0, w1) = (t0[j] - self.room, t1[j] - self.room);
                        rest[j] -= self.lift * (w1 * wm[j] + w0 * wp[j]) / (2.0 * g0[j]);
                    }
                }
                let old = &u[f..][..len];
                if !self.loss.is_null() {
                    let loss = read(self.loss, cells);
                    let (l0, l1) = (&loss[back..][..len], &loss[c..][..len]);
                    for j in 0..len {
                        total[j] += 0.5 * (part0[j] * l0[j] + part1[j] * l1[j]) * old[j].abs();
                    }
                }
                if self.pace.is_null() {
                    steps[..len].fill(self.dt);
                } else {
                    let pace = &read(self.pace, m[0] * sf[0])[f..][..len];
                    for j in 0..len {
                        steps[j] = self.dt * pace[j];
                    }
                }
                let on = &active[f..][..len];
                for j in 0..len {
                    live[j] = if on[j] != 0 { 1.0 } else { 0.0 };
                    spare[j] = if on[j] != 0 { 0.0 } else { old[j] };
                }
                let fixed = coef[6].part(0, len);
                for j in 0..len {
                    let top = live[j] / (total[j] + 1.0 / steps[j]);
                    fixed[j] = (rest[j] + old[j] / steps[j]) * top + spare[j];
                    live[j] = top;
                }
                for one in &coef[..6] {
                    let one = one.part(0, len);
                    for j in 0..len {
                        one[j] *= live[j];
                    }
                }
            }
        }
    }

    /// Sweep *k* over the padded plane *x*, each face from its six neighbours of the sweep before.
    #[inline(always)]
    unsafe fn sweep(&self, x: usize, k: usize) {
        let (old, new) = (7 + k % 2, 8 - k % 2);
        let (a, pad) = (self.axis, self.padded());
        let s = strides(pad);
        let whole = pad[0] * s[0];
        let [t0, t1] = [if a == 0 { 1 } else { 0 }, if a == 2 { 1 } else { 2 }];
        let len = pad[2] - 2;
        let base = self.room_for as *const f64;
        {
            for y in 1..pad[1] - 1 {
                let at = x * s[0] + y * s[1] + 1;
                let line = |k: usize, at: usize| read(base.add(k * whole + at), len);
                let (c0, c1, c2) = (line(0, at), line(1, at), line(2, at));
                let (c3, c4, c5, fixed) = (line(3, at), line(4, at), line(5, at), line(6, at));
                let (x0, x1) = (line(old, at + s[a]), line(old, at - s[a]));
                let (x2, x3) = (line(old, at + s[t0]), line(old, at - s[t0]));
                let (x4, x5) = (line(old, at + s[t1]), line(old, at - s[t1]));
                let out = Shared(self.room_for.add(new * whole + at)).part(0, len);
                for j in 0..len {
                    out[j] = fixed[j] + c0[j] * x0[j] + c1[j] * x1[j] + c2[j] * x2[j]
                        + c3[j] * x3[j] + c4[j] * x4[j] + c5[j] * x5[j];
                }
            }
        }
    }
}

/// The loops again for processors with wider registers. Only the width differs: a fused
/// multiply-add, which would round differently, is not enabled.
#[cfg(target_arch = "x86_64")]
mod wide {
    use super::{make_plain, Balance, Bench, Make, Matrix};
    #[target_feature(enable = "avx2")]
    pub unsafe fn assemble(b: &Balance, x: usize, bench: &mut Bench) {
        b.assemble(x, bench)
    }
    #[target_feature(enable = "avx2")]
    pub unsafe fn sweep(b: &Balance, x: usize, k: usize) {
        b.sweep(x, k)
    }
    #[target_feature(enable = "avx2")]
    pub unsafe fn make(a: &Matrix, from: usize, to: usize, x: &[f64], out: &mut [f64], make: Make) {
        make_plain(a, from, to, x, out, make)
    }
}

unsafe fn assemble(b: &Balance, x: usize, bench: &mut Bench) {
    #[cfg(target_arch = "x86_64")]
    if std::arch::is_x86_feature_detected!("avx2") {
        return wide::assemble(b, x, bench);
    }
    b.assemble(x, bench)
}

unsafe fn sweep(b: &Balance, x: usize, k: usize) {
    #[cfg(target_arch = "x86_64")]
    if std::arch::is_x86_feature_detected!("avx2") {
        return wide::sweep(b, x, k);
    }
    b.sweep(x, k)
}

/// One velocity's balances and sweeps.
///
/// All the sweeps go over the planes in one walk, each a plane behind the one before, so that a
/// plane's coefficients are used up while they are in the cache. Two grids do for that: when a
/// sweep writes a plane, what it writes over has had its last reader. In parts, a part's sweeps
/// each stop one plane shorter at a border with another, and what is left there, a wedge, is done
/// when all the parts are.
unsafe fn solve(b: &Balance, threads: usize) {
    let (pad, m) = (b.padded(), b.faces());
    let (sp, sf) = (strides(pad), strides(m));
    let whole = pad[0] * sp[0];
    let (first, last) = (1, pad[0] - 1);
    let parts = threads.min((last - first) / (2 * b.sweeps + 1)).max(1);
    let cut = |k: usize| first + (last - first) * k / parts;

    // the velocity as it is, with nothing round it, twice: the faces no balance has stay
    let shift = |d: usize| if d == b.axis { 0 } else { 1 };
    let u = read(b.u[b.axis], m[0] * sf[0]);
    let grids = Shared(b.room_for.add(7 * whole)).part(0, 2 * whole);
    let line = |x: usize, y: usize| (x + shift(0)) * sp[0] + (y + shift(1)) * sp[1] + shift(2);
    for grid in grids.chunks_exact_mut(whole) {
        grid.fill(0.0);
        for x in 0..m[0] {
            for y in 0..m[1] {
                grid[line(x, y)..][..m[2]].copy_from_slice(&u[x * sf[0] + y * sf[1]..][..m[2]]);
            }
        }
    }

    let part = |i: usize| {
        let mut bench = b.bench();
        let (from, to) = (cut(i), cut(i + 1));
        for x in from..to + b.sweeps {
            if x < to {
                assemble(b, x, &mut bench);
            }
            for k in 0..b.sweeps.min(x + 1 - from) {
                let low = if i == 0 { from } else { from + k };
                let high = if i + 1 == parts { to } else { to - k };
                if (low..high).contains(&(x - k)) {
                    sweep(b, x - k, k);
                }
            }
        }
    };
    let wedge = |i: usize| {
        for k in 1..b.sweeps {
            for x in cut(i) - k..cut(i) + k {
                sweep(b, x, k);
            }
        }
    };
    if parts == 1 {
        part(0);
    } else {
        (0..parts).into_par_iter().with_max_len(1).for_each(part);
        (1..parts).into_par_iter().with_max_len(1).for_each(wedge);
    }

    let got = read(b.room_for.add((7 + b.sweeps % 2) * whole), whole);
    let out = Shared(b.out).part(0, m[0] * sf[0]);
    for x in 0..m[0] {
        for y in 0..m[1] {
            out[x * sf[0] + y * sf[1]..][..m[2]].copy_from_slice(&got[line(x, y)..][..m[2]]);
        }
    }
}

/// `Solver._momentum` along *many* axes at once: the balances, then the sweeps.
/// # Safety
/// Each of `balances` is as its fields say, with at least two cells along its axis and `room_for`
/// and `out` its own.
#[no_mangle]
pub unsafe extern "C" fn flow_momentum(threads: usize, balances: *const Balance, many: usize) -> i32 {
    let balances = read(balances, many);
    let size: usize = balances.iter().map(|b| b.n.iter().product::<usize>()).sum();
    guarded(threads, size, move |wide| {
        if wide {
            balances.par_iter().with_max_len(1).for_each(|b| solve(b, threads));
        } else {
            balances.iter().for_each(|b| solve(b, 1));
        }
    })
}
