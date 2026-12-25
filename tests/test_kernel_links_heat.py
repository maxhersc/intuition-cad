"""Uneven cooling from `flow` into `thermal` and `stress`, on the REAL kernel (docs/sim/links.md).
SKIPS when no kernel is installed."""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
os.environ["AI_CAD_FREE_MEMORY_MB"] = "2500"

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: the validation case's own number"


def ask(query, **args):
    reply = K.request("measure", query=query, args={"source": SRC, **args}, timeout=900)
    if reply["status"] != "success":
        return {"measured": None, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


section("a plate along the stream, heated evenly: its front is cooled more than its back")
fresh()
ok('add_body("plate", Part.makeBox(120, 40, 4, App.Vector(40, 0, 20)))')
FLOW = dict(bodies=["plate"], domain={"box": [[0, 0, 0], [200, 40, 44]]}, inlet_c=20, k_w_mk=1.0,
            heat=[{"body": "plate", "heat_w": 4}], fans=[{"side": "min x", "flow_m3_h": 3 * 0.04 * 0.044 * 3600}],
            openings=[{"side": "max x"}], sides={"min y": "symmetry", "max y": "symmetry"}, cell_mm=[4, 10, 2],
            detail=[{"box": [[40, 0, 14], [160, 40, 30]], "cell_mm": [4, 10, 1]}], converge=False, time_limit_s=90)
AT = [[x, 20, 22] for x in (42, 60, 100, 140, 158)]
f = ask("flow", **FLOW, probes=AT)
print("  ", f["summary"])
PLATE = dict(body="plate", k_w_mk=1.0, mesh_mm=3, probes=AT, time_limit_s=100)
by_place = ask("thermal", heat=[{"body": "plate", "heat_w": 4}], convection=[{"from": "flow"}], **PLATE)
row = by_place["heat_balance"]["convection"][0]
mean = ask("thermal", heat=[{"body": "plate", "heat_w": 4}], convection=[
    {"faces": 'faces()', "h_w_m2k": row["h_w_m2k"], "ambient_c": row["ambient_c"]}], **PLATE)
own, placed, flat = ([p["temp_c"] for p in m["probes"]] for m in (f, by_place, mean))
print("   along the plate, C: the flow's own", own, "\n   by place", placed, "\n   one average", flat)
check("the heat is all carried off", by_place["heat_balance"]["closes"] and near(row["heat_out_w"], 4, 1e-6), row)
check("given the flow's own heat it gives the flow's own temperatures, to 3 % of the rise, at both ends and between",
      all(near(a - 20, b - 20, 0.03) for a, b in zip(placed, own)), (own, placed))
check("  ...which one average h does not: it has no hot end", max(abs(a - b) for a, b in zip(flat, own))
      > 5 * max(abs(a - b) for a, b in zip(placed, own)), (flat, own))
twice = ask("thermal", heat=[{"body": "plate", "heat_w": 8}], convection=[{"from": "flow"}], **PLATE)
again = ask("flow", **{**FLOW, "heat": [{"body": "plate", "heat_w": 8}]}, probes=AT)
got, want = ([p["temp_c"] - 20 for p in m["probes"]] for m in (twice, again))
print("   at twice the heat, rise by the first flow's cooling", got, "\n   by a flow of its own", want)
check("at twice the heat the hottest place is within 10 % of a flow solved for it", near(max(got), max(want), 0.10), (got, want))
check("the answer says the cooling is by place, and gives h and air as they come out on average", row["from"] == "flow"
      and any("place by place" in a for a in by_place["assumptions"]), by_place["assumptions"])
bent = ask("stress", body="plate", fixed='faces(at="min x")', E_gpa=3, poisson=0.3, mesh_mm=4, thermal={
    "k_w_mk": 1.0, "heat": [{"body": "plate", "heat_w": 8}], "convection": [{"from": "flow"}], "expansion_per_k": 7e-5,
    "reference_c": 20})
check("`stress` takes it in its `thermal`, at the temperatures of the flow", bent["measured"] and near(
    bent["thermal"]["max_temp_c"] - 20, again["max_temp_c"] - 20, 0.03) and bent["thermal"]["heat_balance"]["closes"], bent["summary"])
cold = ask("flow", **{**FLOW, "heat": None, "exchange": True})
got = ask("thermal", heat=[{"body": "plate", "heat_w": 4}], convection=[{"from": "flow"}], **PLATE)
check("a flow with no heat in it gives its cooling too", cold["measured"] and got["measured"]
      and near(got["max_temp_c"] - 20, by_place["max_temp_c"] - 20, 0.10), (got["max_temp_c"], by_place["max_temp_c"]))

raise SystemExit(report(min_checks=7))
