"""The ten agents' tools as the one agent's (`agent_tools.py`), without a
kernel or a network: the parts that do not need the CAD.

The rules being pinned (PIPELINE_REMOVAL.md, 2026-11-29):

  * NO TOOL CALLS A MODEL: over MCP the server runs on a person's Claude login
    with no API key, and the client's model is the intelligence;
  * every tool is offered to the one agent, in both authoring modes, and its
    rules are in its own description (Claude Code cuts a server's
    instructions at about 2,000 characters);
  * a fact is VERIFIED only by a quote found in a page fetched this run;
  * `photo` makes the fetched image the design's reference and shows it;
  * the catalog's index fits one result, and the board and connector tables
    the prompts carried answer `part` when the library has none.

The tools that need the kernel are `test_kernel_agent_tools.py`.
"""
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from _harness import ROOT, check, report, section

os.environ.setdefault("AI_CAD_LOG_DIR", tempfile.mkdtemp(prefix="athena-agent-tools-log-"))

import agent_tools  # noqa: E402
import faults  # noqa: E402
import one_agent  # noqa: E402
import web_facts  # noqa: E402

section("the tools, as the one agent and a client see them")
names = [t["name"] for t in agent_tools.SPECS]
check("every spec has a handler, and every handler a spec",
      set(names) == set(agent_tools.HANDLERS), set(names) ^ set(agent_tools.HANDLERS))
for mode in ("program", "actions"):
    offered = {t["name"] for t in one_agent.tools(mode)}
    check(f"the one agent is offered every ported tool ({mode})",
          set(names) <= offered, set(names) - offered)
check("every description says what the tool does in under 1,200 characters",
      all(40 < len(t["description"]) < 1200 for t in agent_tools.SPECS),
      [(t["name"], len(t["description"])) for t in agent_tools.SPECS])
source = (ROOT / "agent_tools.py").read_text(encoding="utf-8")
check("no ported tool calls a model (it must run over MCP with no API key)",
      not re.search(r"call_text_model|call_anthropic|get_agent_decision|call_vision_model"
                    r"|anthropic_client|tool_backend", source))
check("start_chat is the app's only, so the MCP server leaves it out",
      agent_tools.APP_ONLY == ("start_chat",))


def fake_run():
    sess = SimpleNamespace(id="t", reference_image=None, photo_is_researched=False,
                           image_kind="photo", recipe=[], notes=[])
    return SimpleNamespace(sources=[], facts=[], picture=None, sess=sess,
                           ctx=SimpleNamespace(recipe=[], plan={}, brief=""),
                           pl=SimpleNamespace(_project_folder=None), client_asks=True)


section("research, with the network stubbed")
real = (web_facts.search, web_facts.fetch, web_facts.fetch_reference_photo)
PAGE = ("Raspberry Pi 5 mechanical drawing. The mounting holes are 58 mm apart "
        "along the long edge and 49 mm across.")
try:
    web_facts.search = lambda q: [("Pi 5 drawing", "https://example.org/pi5")]
    run = fake_run()
    text, bad = agent_tools.search(run, {"query": "raspberry pi 5 mechanical drawing"})
    check("search lists titles and URLs", not bad and "https://example.org/pi5" in text, text)
    web_facts.fetch = lambda url, focus="": web_facts.Source(url=url, final_url=url,
                                                           title="Pi 5", text=PAGE)
    text, bad = agent_tools.fetch(run, {"url": "https://example.org/pi5"})
    check("fetch returns the page's text and keeps the page for the quote check",
          not bad and "58 mm apart" in text and len(run.sources) == 1, text)
    text, bad = agent_tools.facts(run, {"facts": [
        {"field": "hole spacing", "value": "58 mm", "source": "https://example.org/pi5",
         "quote": "The mounting holes are 58 mm apart"},
        {"field": "board thickness", "value": "1.6 mm", "source": "https://example.org/pi5",
         "quote": "The board is 1.6 mm thick"}]})
    lines = text.splitlines()
    check("a quote found in the fetched page, with its number in it, is VERIFIED",
          lines[0].startswith("- VERIFIED hole spacing"), text)
    check("  ...and a quote the page does not hold is not",
          not lines[1].startswith("- VERIFIED"), text)
    check("the checked facts are kept with the run", len(run.facts) == 2)
    text, bad = agent_tools.facts(fake_run(), {"facts": [{"field": "x", "value": "1 mm",
                                                          "source": "u", "quote": "1 mm"}]})
    check("with no page fetched, nothing can be checked, and it says to fetch one",
          bad and "fetch" in text, text)

    png = Path(tempfile.mkdtemp()) / "ref.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")
    web_facts.fetch_reference_photo = lambda url, dest: web_facts.Photo(url=url, path=str(png))
    run = fake_run()
    text, bad = agent_tools.photo(run, {"url": "https://example.org/pi5.png"})
    check("photo makes the image the design's reference photo, marked as researched",
          not bad and run.sess.reference_image == str(png) and run.sess.photo_is_researched)
    check("  ...and leaves it for the model to see (an image in the tool result)",
          run.picture == png)
    web_facts.fetch_reference_photo = lambda url, dest: web_facts.Photo(url=url, error="404")
    text, bad = agent_tools.photo(fake_run(), {"url": "https://example.org/x.png"})
    check("a photo that cannot be read is an error with the reason", bad and "404" in text)
finally:
    web_facts.search, web_facts.fetch, web_facts.fetch_reference_photo = real

section("what the prompts carried, and the catalog")
uno = agent_tools.board_or_connector("a case for an Arduino Uno")
check("a published board's drawing answers, said to be the design knowledge",
      "Arduino Uno" in uno and "design knowledge" in uno and "mounting holes" in uno, uno)
pair = agent_tools.board_or_connector("the USB-A stacked pair opening")
check("the longest connector name wins (a stacked pair is not one USB-A)",
      '"USB-A stacked pair"' in pair, pair)
check("something it does not hold is nothing", agent_tools.board_or_connector("a teapot") == "")
index, _ = agent_tools.catalog(None, {})
check("the catalog's index fits its own result limit, and names every operation",
      len(index) <= agent_tools.RESULT_CHARS["catalog"]
      and all(f"{a}:" in index for a in ("spur_gear", "gear_train", "hinge", "helix")),
      len(index))
full, bad = agent_tools.catalog(None, {"ids": ["spur_gear", "nonsense"]})
check("named operations come with their slots, and an unknown id is named",
      "mesh_with" in full and "NOT IN THE CATALOG: nonsense" in full and not bad, full[-200:])
faults.clear()
near_miss, bad = agent_tools.catalog(None, {"ids": ["spur_gears"]})
said = faults.taken()
check("  ...and the usage counts are told what kind of error it was",
      said == {"kind": "validation", "code": "UnknownOperation", "stage": "input"}, said)
check("an id that is nearly right is told the one that is",
      "Closest: spur_gear" in near_miss and bad, near_miss[-200:])
told, bad = agent_tools.catalog(None, {"ids": ["blade", "wing"]})
check("`blade` and `wing` answer their arguments, the forms of a section, and which size is a radius",
      not bad and "hub_mm=None" in told and "hub of RADIUS `hub_mm`" in told and "hole of DIAMETER `bore_mm`" in told
      and "naca2412" in told and '"file"' in told and "control surface" in told, told[:600])
check("the materials come from the kernel's own table",
      "pla" in agent_tools.material_names() and "steel" in agent_tools.material_names())

# The one agent's context (`one_agent._context_text`, which carried the decisions
# noted with the person) went with the app's model loop, MCP_ONLY.md: 1 check.
# 1 check of the person's board went with the board (MCP_ONLY.md).
raise SystemExit(report(min_checks=22))
