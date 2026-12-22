"""Usage: python3 benchmark/research/replay_joints.py RUN_DIR (from the checkout root).

Rebuild a run's last accepted program in a fresh kernel and write its
joints.json (the run's own export timed out). Checks the rebuilt bodies
against the run's state.json before writing anything."""
import json, os, sys, tempfile
from pathlib import Path
run = Path(sys.argv[1])
os.environ["AI_CAD_RUNTIME_DIR"] = tempfile.mkdtemp()
os.environ["AI_CAD_LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.getcwd())
import llm, program_recipe, run_output
last, calls = None, {}
for line in open(run / "transcript.jsonl"):
    try: e = json.loads(line)
    except Exception: continue
    content = (e.get("message") or {}).get("content")
    if not isinstance(content, list): continue
    for c in content:
        if c.get("type") == "tool_use" and c.get("name", "").endswith("__program"):
            calls[c["id"]] = c["input"]["code"]
        if c.get("type") == "tool_result" and c.get("tool_use_id") in calls and not c.get("is_error"):
            last = calls[c["tool_use_id"]]
assert last, "no accepted program"
llm.use_design("replay-" + run.name)
llm.ensure_fusion_ready()
r = llm.send_request_to_fusion("execute_script", timeout=600, script=program_recipe.script_for(last))
assert r.get("status") == "success", str(r)[:400]
out = Path(tempfile.mkdtemp())
run_output.write(out, session="replay", design_id="replay-" + run.name, finished=True)
new = json.loads((out / "state.json").read_text())
old = json.loads((run / "state.json").read_text())
vol = lambda s: sorted((b["name"], round(b.get("volume_cm3") or b.get("volume") or 0, 2)) for b in s["bodies"])
print("old", vol(old)); print("new", vol(new))
assert vol(old) == vol(new), "rebuilt design differs from the run's"
j = json.loads((out / "joints.json").read_text())
assert not j.get("error"), j.get("error")
j["recovered"] = ("rebuilt from the run's last accepted program on 2026-11-27: the run's own "
                  "export timed out at 60 s; bodies matched state.json by name and volume")
(run / "joints.json").write_text(json.dumps(j, indent=2, default=str))
print("wrote", run / "joints.json", len(j["joints"]), "joints")
