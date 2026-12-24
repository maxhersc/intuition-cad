"""How large a `flow` may be, on the real kernel: `max_cells` is the call's to raise or lower, and past it
the only thing refused is what would not fit in the memory that is free (`limits.py`, told here to be
200 MB), each with both figures said. SKIPS when no kernel is installed."""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_FREE_MEMORY_MB"] = "200"        # the kernel started below inherits it

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: test input"


def duct(cell, **more):
    reply = K.request("measure", query="flow", timeout=300, args=dict(
        fans=[{"side": "min x", "flow_m3_h": 0.72}],
        openings=[{"side": "max x"}], domain={"box": [[0, 0, 0], [60, 20, 20]]}, cell_mm=cell, inlet_c=20,
        k_w_mk=200, source=SRC, time_limit_s=60, **more))
    if reply["status"] != "success":
        return {"measured": None, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


section("a block in a duct: the cells it may have, and the memory")
fresh()
ok("add_body('Block', Part.makeBox(10, 10, 10, V(20, 5, 5)))")
few = duct(2.5, max_cells=500)
print("  ", few.get("summary"))
check("more cells than `max_cells`: not solved, the figure said, and what raises it", few.get("measured") is False
      and "`max_cells` raises it" in few["summary"] and "500" in few["summary"], few.get("summary"))
same = duct(2.5, max_cells=5000)
check("raised, the very same is solved", same.get("measured") is True, same.get("summary"))
huge = duct(0.1, max_cells=10**9)
print("  ", huge.get("summary"))
check("raised past what the free memory holds: not solved, and it is the memory that says no", huge.get("measured") is False
      and "memory" in huge["summary"] and "would not fit" in huge["summary"], huge.get("summary"))

raise SystemExit(report(min_checks=3))
