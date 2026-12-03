"""The agent is told what a body IS and how to say it (PART_KINDS.md, step 5), no kernel.

A kind can be forgotten (section 8 of the note): an agent that builds a servo
as a block and never says `kind` gets `made`, and the old failure returns for
that body. The one place that can prevent it is what the agent reads, so this
pins that each place it reads says it: the MCP instructions (inside Claude
Code's cap), the `program` tool's description (the app's and every client's),
`part` and the library's own text for a part, `state`, `bom` and `electrical`.
Prose cannot be verified against a harness, so each phrase is also checked
against a name the code has (`kind=`, `mount`, `library_part`, `mass_g`).
Each check was broken on purpose; the list is in the commit that added it.
"""
import os

from _harness import check, report, section

os.environ["AI_CAD_AUTHORING"] = "program"

import athena_mcp  # noqa: E402
import one_agent  # noqa: E402
import parts_library  # noqa: E402
import program_recipe  # noqa: E402

offered = {t["name"]: t for t in athena_mcp.mcp_tools()}
text = athena_mcp.instructions()

section("the MCP instructions")
check("they still fit under Claude Code's cap", len(text) <= athena_mcp.MCP_LIMIT,
      (len(text), athena_mcp.MCP_LIMIT))
check("they say what a body IS and the three kinds a design states, naming no particular object",
      "kind=" in text and "made" in text and "bought" in text and "hardware" in text
      and "servo" not in text, text[-700:])
check("  ...that a bought part is a library part (or a stand-in that says what it stands for), "
      "and how to carry it",
      "library_part(id)" in text and "library=" in text and "mass_g=" in text
      and "mount(body, on=, by=[screws])" in text, text[-700:])
check("  ...and what they said before is still there (held, build, project, at once)",
      all(w in text for w in ("`build`", "`project`", "sealed in", "at once")))
check("every keyword it names is one the harness has: kind, library, mass_g, length_mm and mount "
      "are arguments or names of the program",
      all(w in one_agent.PROGRAM_HELP for w in ("kind=", "library=", "mass_g", "mount(")))

section("the program tool: the app's and every client's")
help_text = one_agent.PROGRAM_HELP
check("it says the five kinds and what each means for a body",
      all(w in help_text for w in ("`made`", "`bought`", "`hardware`", "`stock`", "`reference`")),
      help_text[-900:])
check("  ...that `library_part` is a real part from the library, with interfaces",
      "`library_part(id)` is a real part from the library" in help_text
      and "`.interfaces`" in help_text)
check("  ...how a stand-in says what it stands for, with the mass and where it came from",
      'kind="bought", library=id, mass_g=' in help_text
      and "mass_source" in help_text and "told how far its size is from the part" in help_text)
check("  ...that a bought mass with no mass_g is MISSING and never a density guess",
      "MISSING, never a density guess" in help_text)
check("  ...and `mount`: its own part, `.mounted`, what `held` reads, which part a joint names",
      all(w in help_text for w in ("`mount(body, on=, by=[screws])`", "`.mounted`", "`held` reads the screws",
                                   "a joint a mounted body drives names that body's part")))
check("the tool a client sees carries it too", "SAY WHAT EACH BODY IS" in offered["program"]["description"]
      and "mount(body, on=" in offered["program"]["description"])
check("the typed `mass` query says a bought body weighs what its maker says",
      "A bought body weighs what its maker says" in one_agent.SIMULATE_HELP)

section("part, the library's own text, state, bom and electrical")
check("`part` says a servo, motor, bearing, board, cell and connector are bought and a screw is "
      "hardware, what library_part builds, and that a stand-in says what it stands for",
      all(w in offered["part"]["description"] for w in ("BOUGHT", "HARDWARE", "library_part(id)", "stand-in")),
      offered["part"]["description"])
lib = parts_library.library()
sg90 = parts_library.render_entry(lib, "towerpro-sg90")
check("the library's text for an SG90 says it is bought, what library_part builds, and the stand-in form",
      "kind bought" in sg90 and "BOUGHT: one purchased unit" in sg90
      and 'library_part("towerpro-sg90").at(' in sg90 and 'kind="bought", library="towerpro-sg90"' in sg90
      and "mass_source" in sg90, sg90[:700])
screw = parts_library.render_entry(lib, "iso-4762-m3")
check("  ...a screw's says hardware, held by its thread, and is not told to be mounted as a servo",
      "kind hardware" in screw and "HARDWARE: bought by standard and size" in screw
      and "BOUGHT:" not in screw, screw[:500])
saved = lib.entries["towerpro-sg90"]
lib.entries["towerpro-sg90"] = {**saved, "kind": "hardware"}
try:
    forced = parts_library.render_entry(lib, "towerpro-sg90")
finally:
    lib.entries["towerpro-sg90"] = saved
check("  ...an entry that states its own kind is rendered by it, not by its category",
      "kind hardware" in forced and "HARDWARE:" in forced and "BOUGHT:" not in forced, forced[:300])
check("`state` says each body's kind, that made is assumed when nobody said, and shape_drift and mount",
      all(w in offered["state"]["description"] for w in ("`kind`", "`kind_stated` false", "`shape_drift`", "`mount`")),
      offered["state"]["description"])
check("`bom` says its sections, that a body with no kind is named assumed made, that a bought mass is "
      "the maker's or MISSING, and that an electrical component naming its body is counted once",
      all(w in offered["bom"]["description"] for w in ("MAKE", "BUY", "assumed made", "MISSING, never a density-table guess",
                                                      "counted ONCE, in BUY")), offered["bom"]["description"])
check("  ...and no longer says the electrical mass is left out because a servo would be counted twice",
      "count it twice" not in offered["bom"]["description"])
check("`electrical_show` says a component has a `body`",
      "the `body` each is" in offered["electrical_show"]["description"])

section("the harness's own words agree with the prompts")
check("the unresolved-library sentence the kernel gives a stand-in is the one `part` is pointed at",
      "look the part up with `part`" in program_recipe._standin_spec(lib, "no-such-part", None)["unresolved"])
check("every tool description is still inside the repo's pinned length (100 to 5,200 characters)",
      all(100 <= len(t["description"]) <= 5200 for t in offered.values()),
      {n: len(t["description"]) for n, t in offered.items() if not 100 <= len(t["description"]) <= 5200})

raise SystemExit(report(min_checks=18))
