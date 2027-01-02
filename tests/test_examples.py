"""The example projects (`examples/`) and the listing files (`listing/`), read as
files: no kernel, no network. `test_kernel_examples` builds and checks the
examples through the real server.

Each example must be a project a person can open: designs that parse, a
`project.toml` whose every requirement `project_check` reads without a problem
and names a design that is there, an `ATHENA.md`, a README that names every
requirement it states, and a small picture. The listing files must say the
version, the wheel's URL and the package name the code says, and
`server.json` must stay inside the registry's limits.
"""
import ast
import json
import re
import struct
import tomllib

from _harness import ROOT, check, report, section

import acceptance
import intuition_cad
import program_recipe
import project_check

EXAMPLES = ROOT / "examples"
LISTING = ROOT / "listing"
NAMES = ("desk-robot-arm", "dock-robot", "gearbox", "hinged-box", "pi-zero-case", "rc-car", "wall-bracket")

section("the examples")
found = sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir())
check("the seven example projects are there, and nothing else", tuple(found) == NAMES, found)
index = (EXAMPLES / "README.md").read_text()
check("examples/README.md links each one", all(f"[`{n}/`]({n}/)" in index for n in NAMES))

for name in NAMES:
    section(name)
    folder = EXAMPLES / name
    for f in ("README.md", "ATHENA.md", "project.toml", "picture.png"):
        check(f"{name} has {f}", (folder / f).is_file())
    designs = sorted(folder.glob("parts/*.py")) + sorted(folder.glob("assemblies/*.py"))
    check("it has at least one design in parts/", any(p.parent.name == "parts" for p in designs))
    for d in designs:
        code = d.read_text()
        try:
            ast.parse(code)
            parsed = True
        except SyntaxError as exc:
            parsed = str(exc)
        check(f"{d.relative_to(folder)} parses and states its numbers in P",
              parsed is True and program_recipe.params(code), parsed)
    loaded = project_check.load_requirements(folder)
    check("project.toml is read with no problem and no note",
          loaded.present and not loaded.problems and not loaded.notes, loaded.problems + loaded.notes)
    raw = tomllib.loads((folder / "project.toml").read_text())["requirement"]
    check("every requirement is read (none dropped)", len(loaded.requirements) == len(raw),
          [r.id for r in loaded.requirements])
    for r in loaded.requirements:
        check(f"  {r.id}: a kind the harness has, stated well, on a design that is there",
              r.item and r.item["kind"] in acceptance.KINDS and not r.problem
              and (folder / r.design).is_file(), (r.design, r.problem))
    readme = (folder / "README.md").read_text()
    check("the README names every requirement and shows the picture",
          all(f"`{r.id}`" in readme for r in loaded.requirements) and "(picture.png)" in readme,
          [r.id for r in loaded.requirements if f"`{r.id}`" not in readme])
    check("the README says what to ask", "## Open it" in readme and "## What the checks show" in readme)
    check("the printer is stated in [print], with where it came from",
          {"nozzle_mm", "layer_mm", "source"} <= set(raw and tomllib.loads(
              (folder / "project.toml").read_text()).get("print", {})))
    png = (folder / "picture.png").read_bytes()
    width, height = struct.unpack(">II", png[16:24]) if png[:8] == b"\x89PNG\r\n\x1a\n" else (0, 0)
    check("the picture is a PNG at most 640 px wide and under 150 KB",
          0 < width <= 640 and len(png) < 150_000, (width, height, len(png)))

section("the listing files")
version = intuition_cad.__version__
server = json.loads((LISTING / "mcp-registry" / "server.json").read_text())
pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
check("server.json names the 2025-12-11 schema and a GitHub-auth name",
      server["$schema"].endswith("/2025-12-11/server.schema.json")
      and re.fullmatch(r"io\.github\.maxhersc/[a-zA-Z0-9._-]+", server["name"]), server["name"])
check("its description is within the registry's 100 characters",
      0 < len(server["description"]) <= 100, len(server["description"]))
pkg = server["packages"][0]
check("its version and the package's are the release's",
      server["version"] == version and pkg["version"] == version, (server["version"], version))
check("its package is the pyproject's name, run by uvx with `serve`",
      pkg["identifier"] == pyproject["project"]["name"] and pkg["runtimeHint"] == "uvx"
      and pkg["packageArguments"] == [{"type": "positional", "value": "serve"}]
      and pkg["transport"] == {"type": "stdio"})
modules = "".join(p.read_text(encoding="utf-8") for p in ROOT.glob("*.py"))
unread = [v["name"] for v in pkg.get("environmentVariables", [])
          if f'os.environ.get("{v["name"]}"' not in modules]
check("each environment variable it names is one the code reads", not unread, unread)
check("every string in it is under the registry's 4096 bytes, the file under 131072",
      len(json.dumps(server).encode()) < 131072
      and all(len(s.encode()) < 4096 for s in re.findall(r'"([^"]*)"', json.dumps(pkg))))
for f in ("smithery/smithery.yaml", "claude-directory.md"):
    text = (LISTING / f).read_text()
    check(f"{f} installs this release from PyPI, with no GitHub download link",
          (f"intuition-cad@{version}" in text or f"intuition-cad=={version}" in text)
          and not re.findall(r"https://github\.com/\S+?\.whl", text))
check("claude-directory.md's one line is server.json's description",
      server["description"] in (LISTING / "claude-directory.md").read_text())
pitch = (LISTING / "pitch.md").read_text()
check("the pitch has one paragraph, three bullets and the awesome-list line",
      pitch.count("\n- **") == 3 and "- [maxhersc/intuition-cad](" in pitch)
checklist = (LISTING / "CHECKLIST.md").read_text()
listed = sorted(p.relative_to(LISTING).as_posix() for p in LISTING.rglob("*") if p.is_file()
                and p.name != "CHECKLIST.md")
check("CHECKLIST.md names every listing file", all(f"`{f}`" in checklist for f in listed), listed)
check("  ...and lists the registry first, by the name the README proves is ours",
      checklist.index("MCP Registry") < checklist.index("Glama")
      and f"<!-- mcp-name: {server['name']} -->" in (ROOT / "README.md").read_text())
logo = (LISTING / "logo-400.png").read_bytes()
check("the 400 x 400 logo is a PNG of that size",
      logo[:8] == b"\x89PNG\r\n\x1a\n"
      and int.from_bytes(logo[16:20], "big") == 400 and int.from_bytes(logo[20:24], "big") == 400)
readme = (ROOT / "README.md").read_text()
check("the README has Examples and Where to find it, linking examples/ and the Glama listing",
      "## Examples" in readme and "## Where to find it" in readme
      and "(examples/)" in readme and "(https://glama.ai/mcp/servers/maxhersc/intuition-cad)" in readme)
check("  ...and shows every example's picture",
      all(f"examples/{n}/picture.png" in readme for n in NAMES))

section("the Claude plugin")
plugin = ROOT / "plugin"
manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())
locked = (plugin / "uv.lock").read_text()
v = manifest["version"]
check("the manifest, the pin and the lockfile name one version",
      f'"intuition-cad=={v}"' in (plugin / "pyproject.toml").read_text()
      and f'name = "intuition-cad"\nversion = "{v}"' in locked, v)
server_cfg = json.loads((plugin / ".mcp.json").read_text())["mcpServers"]["intuition-cad"]
check("the server runs from the frozen lockfile, the file in the plugin",
      server_cfg["command"] == "uv" and "--frozen" in server_cfg["args"]
      and server_cfg["args"][-2] == "${CLAUDE_PLUGIN_ROOT}/server.py")
check("  ...and may fetch Python 3.14, which few machines have yet",
      "--no-python-downloads" not in server_cfg["args"], server_cfg["args"])
check("the server is passed the person's project folder, and goes there",
      server_cfg["args"][-1] == "${CLAUDE_PROJECT_DIR}"
      and "os.chdir(project)" in (plugin / "server.py").read_text())
check("  ...and reads no environment variable, which HOL's scan rates high risk",
      "os.environ" not in (plugin / "server.py").read_text())

anti = ROOT / "antigravity-plugin"
ag = json.loads((anti / "plugin.json").read_text())
ag_run = json.loads((anti / "mcp_config.json").read_text())["mcpServers"]["intuition-cad"]
check("the Antigravity plugin runs the version it names",
      ag_run["args"] == [f"intuition-cad@{ag['version']}", "serve"], ag_run["args"])
check("  ...and carries its logo and three prompts",
      (anti / ag["logo"]).is_file() and len(ag["suggestedPrompts"]) == 3)

raise SystemExit(report(min_checks=87))
