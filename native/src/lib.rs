//! Native kernels for the loops numpy is too slow at. A plain C interface,
//! loaded with ctypes by `kernel/athena_kernel/native.py`; every caller keeps
//! its numpy path, which is the reference the tests compare against.

mod flow;
mod raster;
mod topopt;

/// Changed when any exported signature changes; the loader refuses a library
/// that answers another number.
#[no_mangle]
pub extern "C" fn athena_abi() -> u32 {
    1
}
