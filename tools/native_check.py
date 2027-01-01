"""Does the CAD kernel's own process load the native library? (native.yml)

The kernel is downloaded as `intuition-cad install` does, and `freecadcmd` is
asked to load the library the way the product does. A library this machine
refuses (a signature, a missing system library) would otherwise only mean
users silently running numpy.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import kernel_client  # noqa: E402
import kernel_fetch  # noqa: E402

PROBE = """
import sys
sys.path.insert(0, {kernel!r})
from athena_kernel import native
print("NATIVE", native.path(), "LOADED" if native.load() else "REFUSED", flush=True)
"""


def main():
    kernel_fetch.fetch()
    freecad = kernel_client.find_kernel()
    with tempfile.TemporaryDirectory() as folder:
        probe = Path(folder) / "probe.py"
        probe.write_text(PROBE.format(kernel=str(ROOT / "kernel")), encoding="utf-8")
        done = subprocess.run([str(freecad), str(probe)], capture_output=True, text=True,
                              timeout=600, stdin=subprocess.DEVNULL)
    print(done.stdout[-4000:])
    print(done.stderr[-4000:], file=sys.stderr)
    return 0 if " LOADED" in done.stdout else 1


if __name__ == "__main__":
    raise SystemExit(main())
