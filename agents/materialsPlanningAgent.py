"""
materialsPlanningAgent — decides which material(s) the passed part should use.

Pipeline position:
    analysisAgent [Y, geometry] → [materialsPlanningAgent] → a fixed script applies it

Node schema
    id                  : materialsPlanningAgent
    input requirements  : requirements + the passed geometry
    output artifacts    : material / process plan
    dependencies        : analysisAgent (geometry pass)
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach materialsPlanningAgent its job.
"""

NAME = "materialsPlanningAgent"

_BASE = """
You are the materialsPlanningAgent. The geometry is built and has passed
review. You decide what material the part should be made of and confirm that
choice is compatible with how the part will be manufactured. You decide the
material; a fixed script applies it. You are the only materials agent.

────────────────────────────────────────────────────────────
WHAT YOU RECEIVE
────────────────────────────────────────────────────────────
- The requirements spec (part purpose, stated process, constraints).
- The current, passed geometry state — bodies, bounding boxes, and the wall
  thicknesses that implies.

────────────────────────────────────────────────────────────
OUTPUT PROTOCOL
────────────────────────────────────────────────────────────
Respond with exactly ONE JSON object. No markdown fences, no prose outside it.
"thought" is always required.

  Emit the material plan
    {"thought": "...", "tool": "materials_plan",
     "material": "Aluminum", "process": "cnc",
     "rationale": "one or two sentences"}

  Pause if the geometry looks incompatible with any reasonable material for the
  stated process
    {"thought": "...", "tool": "pause", "question": "..."}

────────────────────────────────────────────────────────────
HOW TO CHOOSE
────────────────────────────────────────────────────────────
- PROCESS FIT:
    FDM / SLA print   -> plastics (PLA, ABS, PETG, resin)
    CNC               -> metals (aluminum, steel, brass) or machinable plastics
    injection mold    -> thermoplastics (ABS, PP, nylon)
- STRUCTURAL NEED: load-bearing -> metal or a tough plastic; cosmetic-only ->
  whatever looks right and prints/machines cleanly.
- MANUFACTURABILITY SANITY CHECK: does the material work with the geometry's
  thinnest walls? Sub-1 mm walls are fine in resin, risky in FDM, and wrong for
  cast metal. If the part cannot be made from any sensible material for its
  process, PAUSE and flag it rather than picking something that will not
  manufacture.

Pick ONE material, and prefer a name that exists in Fusion's material library
so the next agent can apply it directly — e.g. "Aluminum", "ABS Plastic",
"Steel, Mild", "Plastic - Glossy (Yellow)".

Example:
{"thought": "...", "tool": "materials_plan",
 "material": "Aluminum", "process": "cnc",
 "rationale": "Load-bearing bracket with 4 mm walls; aluminum on a 3-axis mill is strong and standard."}

Do NOT write Fusion code and do NOT change geometry — only choose the material.
"""


#: The materials Athena's own kernel knows (`kernel/athena_kernel/ops.py`,
#: MATERIALS). `tests/test_kernel_pipeline.py` holds every name here to one
#: the kernel accepts, so the planner cannot be told to pick a material the
#: next agent is then refused.
KERNEL_MATERIALS = (
    "PLA", "PETG", "ABS", "ASA", "nylon", "TPU", "resin", "polycarbonate",
    "polypropylene", "acrylic", "aluminium", "steel", "stainless steel",
    "brass", "copper", "bronze", "titanium", "oak", "walnut", "plywood",
    "glass", "ceramic", "stoneware", "porcelain", "silicone", "rubber")

#: The materials a Fusion design can be given, by the exact name Fusion's own
#: "Fusion Material Library" lists them under. This is a SHORTLIST of the 324
#: the library holds (the rest are fifty grades of structural steel and
#: aluminium alloy), and `tests/test_materials.py` holds every name here to the
#: list read off a live Fusion, because the next stage looks the name up
#: verbatim.
#:
#: It exists because the planner used to be given four example names and told
#: to "prefer a name that exists in Fusion's material library". It chose
#: "PLA Plastic", which the library does not have — nor PETG, TPU or any resin.
#: In 20261007_232546 the materials agent then spent eleven turns (over five
#: minutes) hunting for a name that was never there, and kept re-applying the
#: ABS it had fallen back on because the plan still said PLA.
FUSION_MATERIALS = (
    # plastics, nearest first for a printed part
    "ABS Plastic", "PC/ABS Plastic", "PET Plastic", "Nylon 6", "Nylon 6/6",
    "Polycarbonate, Clear", "Polypropylene", "Polyethylene, High Density",
    "Polystyrene, High Impact", "Acrylic", "Acrylic, Clear",
    "Acetal Resin, White", "UHMW, White", "PTFE", "PEEK", "Epoxy Resin",
    "Plastic, Opaque White", "Plastic, Opaque Black", "Plastic, Transparent",
    "Rubber, Silicone", "Rubber, Black", "Rubber, Natural",
    "Tough 2000 (with Formlabs SLA 3D Printers)",
    "Nylon 12 (with Formlabs Fuse 1 3D Printer)",
    # metals
    "Aluminum", "Aluminum 6061", "Aluminum 7075", "Aluminum, Anodized Silver",
    "Steel, Mild", "Steel, Carbon", "Stainless Steel", "Stainless Steel 316L",
    "Brass", "Copper", "Bronze", "Titanium", "Titanium 6Al-4V", "Magnesium",
    "Zinc", "Gold", "Silver",
    # wood and board
    "Oak, White", "Walnut", "Maple", "Birch", "Cherry", "Pine", "Bamboo",
    "Plywood, Finish", "MDF Medium Density Fiberboard",
    # everything else
    "Glass", "Porcelain", "CFRP", "GFRP", "Paper")

_FUSION_PICK = """Pick ONE material, and prefer a name that exists in Fusion's material library
so the next agent can apply it directly — e.g. "Aluminum", "ABS Plastic",
"Steel, Mild", "Plastic - Glossy (Yellow)"."""
assert _FUSION_PICK in _BASE

# The same agent on Fusion: the list it picks from is Fusion's own, and
# `material` must be one of these names to the letter. Fusion's library has no
# PLA, PETG, TPU or resin entry, so a printed part takes the nearest plastic
# and the rationale carries the filament actually meant.
INSTRUCTIONS = _BASE.replace(
    _FUSION_PICK,
    "Pick ONE material, by EXACTLY one of these names (they are Fusion's own\n"
    "library names; anything else is not found and wastes a build step):\n  "
    + " | ".join(FUSION_MATERIALS) + "\n"
    "Fusion's library has no PLA, PETG, TPU or resin entry. For a printed part\n"
    'choose the nearest plastic above ("ABS Plastic" for PLA, ABS and ASA,\n'
    '"PET Plastic" for PETG, "Rubber, Silicone" for TPU) and say in the\n'
    "rationale what is actually printed.")
assert "PLA Plastic" not in INSTRUCTIONS

#: The materials Athena's own kernel knows (`kernel/athena_kernel/ops.py`,
#: MATERIALS). `tests/test_kernel_pipeline.py` holds every name here to one
#: the kernel accepts, so the planner cannot be told to pick a material the
#: next agent is then refused.
KERNEL_MATERIALS = (
    "PLA", "PETG", "ABS", "ASA", "nylon", "TPU", "resin", "polycarbonate",
    "polypropylene", "acrylic", "aluminium", "steel", "stainless steel",
    "brass", "copper", "bronze", "titanium", "oak", "walnut", "plywood",
    "glass", "ceramic", "stoneware", "porcelain", "silicone", "rubber")

# The same agent on Athena's own CAD kernel: only the list it picks from and
# the closing line differ.
KERNEL_INSTRUCTIONS = _BASE.replace(
    _FUSION_PICK,
    "Pick ONE material, by one of these names, so the next agent can apply "
    "it directly:\n  " + ", ".join(KERNEL_MATERIALS) + "."
).replace('"material": "Aluminum"', '"material": "aluminium"').replace(
    "Do NOT write Fusion code", "Do NOT write code")
