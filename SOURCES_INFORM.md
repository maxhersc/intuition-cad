# A stated figure gives a real result; its source informs, it never gates

Design note, 2026-12-08. Owner's decision, in their words:

> "Those guess tags and stuff for when an agent estimates a material's strength
> and similar things were designed for small models that get things wrong, the
> current product is designed for frontier models, so it's just holding it back."

and, before it: "why don't we just let the agent give that info (what the part
is made of, and the load(s)) so it gets real results?"

## 1. Why

In the 2026-12-04 A/B (`/Users/Shared/athena-bench/ab-2026-12-04b/RESULTS.md`)
no run called `motion`, `drive`, `modal`, `buckling`, `stress`, `thrust` or
`drag`, although every run was given the tool and its description in full. The
final reports name exactly the questions those queries answer and say they were
not analysed ("I didn't analyse torque or tooth strength … you didn't give a
motor", "I did not analyse stress, deflection or screw pull-out", "Torque
margin covers holding still only"). The briefs state no modulus, yield or motor
figures; the `simulate` description says a `guess` source is "answered NOT
MEASURED … never a number". An agent that knows PLA is about 3.5 GPa, and says
honestly that it knows it rather than read it, gets no analysis at all.

The source rules were written when the agents were small, unreliable models
(the NVIDIA period), to keep a made-up number from passing as a fact. The
product now runs on frontier models. Withholding a result because of where a
figure came from costs every analysis and protects against little.

## 2. The rule

1. **A figure the caller states is used.** A modulus, yield stress, Poisson's
   ratio, density, mass, load, rating, efficiency, motor figure, thrust table,
   drag coefficient or print setting that is stated is used, and the real
   result is returned, whatever its source tag.
2. **The source is information.** It stays in the call shape (`source`,
   `<field>_source`, `{value, source}`) and in the answer: which figures came
   from the brief, a datasheet, a measurement, a calculation, or the caller's
   own knowledge (`guess`, read as "the agent's own estimate"). An untagged or
   missing source is still recorded as `guess`. A source is never a reason to
   withhold a number, to read NOT MEASURED or INCOMPLETE, or to refuse a
   verdict.
3. **What is genuinely missing still says so.** No number at all (a body with
   no mass and no material, no load, nothing fixed, no stall torque, no thrust
   table), a solver that is not installed, a mesh that cannot be made, a sweep
   or slice cut by its time limit: these are not a figure with a weak source,
   they are a result that does not exist, and they keep their NOT MEASURED or
   INCOMPLETE answers and their bound rules (an incomplete total mass that
   already breaks a maximum still fails; a cut-short sweep never clears).
4. **Acceptance judges on the numbers.** An item passes or fails on the real
   result; the verdict text lists the figures it rests on and their sources, so
   a person or a reviewer can see when a pass leans on the agent's own
   estimate. (The owner's question of 2026-12-08, whether such an item may
   pass, was left open in this conversation; this note takes the recommended
   answer, "pass, with the figures shown". If the owner chooses "show but do
   not pass", it is one switch in `acceptance.py`, item 5 of §4.)
5. **Built-in estimates stay, labelled.** `motors.GUESS_ERROR_DEG` (a servo's
   unpublished position-loop gain) and the kernel's density table are the
   code's own estimates; they are used as before and labelled as before.

## 3. What changes, module by module

Found by `grep -i "guess\|NotMeasured\|INCOMPLETE"` over the product modules on
`a083443`. "Gate" = a place where a source tag decides whether a number or a
verdict comes back.

| Module | Gate today | After |
|---|---|---|
| `kernel/athena_kernel/stress_inputs.py` (`parse_material`) | `E` (and density for gravity) with no source or `guess` → `NotMeasured`; yield unsourced → no safety factor | used; `E_guessed` / `yield_guessed` / `density_guessed` flags and a line in `assumptions`; safety factor always given when a yield is stated |
| `kernel/athena_kernel/stress.py` | as above; `guessed` marks | solved; the answer lists the figures and their sources |
| `kernel/athena_kernel/fem_modes.py` (`modal`, `buckling`) | guessed modulus or density → NOT MEASURED | solved, labelled (as Poisson's ratio already is, `_guess_words`) |
| `kernel/athena_kernel/structural.py` (`beam`, `buckle`, `parse_source`) | already computes; prints "GUESSED material values" | unchanged in numbers; wording becomes "the caller's own estimate" |
| `kernel/athena_kernel/mechanics.py` (`mass`, `balance`, `statics`) | a guessed mass is listed `guessed`; ratings compared | unchanged except wording; check no verdict is withheld on a guess |
| `kernel/athena_kernel/drive.py`, `motors.py` | a guessed figure or unstated efficiency → `incomplete`, `would` holds the numbers | `holds` / `cannot_hold` on the numbers, figures listed; `incomplete` only for a missing number or a cut sweep |
| `kernel/athena_kernel/motion.py` | numbers returned, but `measured` false on any guess | `measured` true on stated figures; guesses listed |
| `kernel/athena_kernel/aero.py`, `aero_inputs.py`, `transmission.py` | guessed thrust table, Cd or efficiency marked; check for any withheld verdict | verdicts on the numbers, figures listed |
| `kernel/athena_kernel/print_inputs.py` + print acceptance kinds | a guessed setting can fail an item, never pass it | judged both ways, settings listed |
| `kernel/athena_kernel/kinds.py` (`mass_of`) | a stated mass with no tag is kept as `guess` | unchanged (already used) |
| `electrical.py` (`power`, `harness`) | a bare, unsourced or `guess` number → INCOMPLETE, never OK | OK / OVER on the numbers, each figure's source listed; INCOMPLETE only for a missing number |
| `acceptance.py` | `guess` source, guessed mass, guessed limit → NOT MEASURED (`_fem_result`, the machine kinds, print kinds, `joint_torque`'s `limit_source`) | judged on the numbers; verdict text lists the figures and sources; one switch (`AGENT_FIGURES_PASS`, default True) |
| `ranges.py` | rewords a ranged `guess` to `calculated` so it does not void the verdict | the rewording is no longer needed; ranges stay as a way to test a spread |
| `one_agent.py` (`SIMULATE_HELP`, `SIMULATE_DETAIL`), `athena_mcp.py` (`MCP_DESCRIPTIONS`), `acceptance`'s help text | "a `guess` source … is answered NOT MEASURED, never a number"; "No modulus, yield … is stored anywhere: you supply them, with their source" | "Give the figures you believe are right and say where each came from (brief, datasheet, measured, calculated, or your own estimate); they are used and listed in the answer. A figure you are unsure of can be a range." Descriptions stay within 5,200 characters. |
| `CLAUDE.md`, `docs/sim/*.md`, `PRINT_CHECK.md`, `SIMULATION_MACHINES.md` lines that state the gate | describe it | describe the new rule; `test_contracts` reads them |

## 4. Order of commits

Each with its tests updated and passing (`python3 tests/run_tests.py <filter>`),
lint clean (`python3 -m ruff check . --select F,E9`), no `min_checks` floor
lowered: a check that pinned "a guess is NOT MEASURED" is rewritten to pin "a
guess is solved, and listed", which keeps the count.

1. `stress_inputs.py`, `stress.py`, `fem_modes.py` and their tests
   (`test_stress_inputs`, `test_kernel_stress`, the FEM modes tests).
2. `drive.py`, `motors.py`, `motion.py`, `transmission.py`, `aero*.py` and their
   tests.
3. `print_inputs.py` and the print acceptance kinds.
4. `electrical.py` (`power`, `harness`) and `test_electrical`.
5. `acceptance.py` (with `AGENT_FIGURES_PASS`) and its tests
   (`test_acceptance`, `test_acceptance_machines`, `test_acceptance_print`,
   the kernel ones); `ranges.py` simplified.
6. The texts: `SIMULATE_HELP`, `SIMULATE_DETAIL`, MCP descriptions, acceptance
   help; `test_simulate_queries`, `test_one_agent`, `test_athena_mcp`,
   `test_contracts`.
7. `CLAUDE.md` and the notes; the full suite once.

## 5. Not changed

- Nothing is looked up or stored: no materials table (the owner's 2026-12-04
  decision stands). The figures are the caller's.
- `parts_library` keeps "no dimension from memory": a library entry is a
  published record other people rely on, not a figure for one analysis.
- Measurement limits are not sources: time limits, coarse sweeps, mesh
  convergence, a peak at a constraint, a solver that is missing.

## 6. Not verified

Built 2026-12-08/09 in seven commits on `claude/compassionate-ptolemy-92y301`
(f73544c, 573126e, c49e688, 6106903, e49d7f8, 0c8960a and the docs commit),
on Linux with FreeCAD 1.1.3, gmsh 4.15.2, ccx 2.24 and MuJoCo 4.1.0, so every
kernel test touched RAN; none skipped. Each rewritten check was broken on
purpose once and seen to fail.


- That agents, given the new text, run the simulations: needs the A/B on briefs
  where strength, speed or vibration decides the design (the next step after
  this).
- That a frontier model's own figures are close enough: no comparison of its
  estimates with datasheets has been made.
- The Mac app (being removed in the MCP-only work) is not touched or tested.
- Left as they were, on purpose: `structural.parse_source` still refuses a
  `masses` entry whose source is missing or untagged in `mass`, `balance` and
  `statics` (§3 lists `mechanics` as wording only, so the refusal was not
  touched; an agent that writes `"source": "guess"` gets its number used);
  `motors.GUESS_ERROR_DEG`'s built-in gains are still labelled RESTING ON
  GUESSED GAINS (rule 5: the code's own estimates); `bom` and `electrical`'s
  validation still list an unsourced rating as information.
- `drive`: an unstated transmission efficiency (taken as 1) no longer makes a
  verdict `incomplete`; it is said, and the demand reads low. Following §3
  literally; whether the owner wants an unstated efficiency treated as missing
  data instead is not decided here.
- The `AGENT_FIGURES_PASS = False` path is tested on the machine, fem and
  print kinds without a kernel; with a kernel only through the True path.
- No live agent has seen the new descriptions; `SIMULATE_HELP` is 4,981 of
  5,200 characters, `accept`'s description is inside 5,200.
- `test_kernel_stress` fails two Lame thick-tube checks (radial stress on the
  2 mm and 1.5 mm meshes) under ccx 2.24 on Linux, as `docs/LINUX.md` records;
  not loosened, and unrelated to this change (they fail before it too).
- The full suite (Linux, 2026-12-09, after the seven commits): 216 of 217 modules passed, 14,174 assertions. The one failure is `test_kernel_stress` (101 assertions, 2 failed): the thick-tube Lamé checks on the 2 mm mesh (radial -8.97 MPa against -10, outside 10 %) and the 1.5 mm mesh (hoop -1.1 %, radial -9.64 against -10, outside 2 %), the ccx 2.24 difference `docs/LINUX.md` records; not loosened. No kernel module skipped.
