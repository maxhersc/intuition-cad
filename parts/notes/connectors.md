# Connectors (category `connector`)

Entered 2026-11-07 from datasheets fetched that day. Every number is a maker's own drawing figure,
recorded as `facts` (owner's decision for this batch); nothing is from memory or from `CONNECTORS`.
All active entries are `single-source` (one maker's specific part). Each entry's `sources` object is inline.

| Entry id | What | Source |
|---|---|---|
| `wurth-632723300011-usb-c` | USB Type-C receptacle, horizontal THR/SMT: shell 8.34, overall width 8.74, depth 11.79, height 2.96 | Würth datasheet 632723300011, rev 003.000, 2025-09-04 |
| `wurth-629105136821-micro-usb-b` | micro-USB B, horizontal SMT: 7.4 x 5.0 x 2.4 | Würth drawing 629 105 136 821, rev P, 2015-07-31 |
| `wurth-685119134923-hdmi-a` | HDMI Type A: shell 14.5 x 5.55, width over tabs 15, depth 11.6 | Würth 685119134923, rev 001.002, 2022-09-13 |
| `wurth-685119136923-hdmi-c-mini` | Mini HDMI (C): shell 10.5 x 2.5, depth 7.6, height 3.3 | Würth 685119136923, rev 001.004, 2023-04-17 (status PCN) |
| `wurth-685119248123-hdmi-d-micro` | Micro HDMI (D): shell 6.5 x 2.3, depth 7.5, height 3.0 | Würth 685119248123, rev 002.000, 2023-12-21 |
| `samesky-pj-002a-dc-jack` | DC jack: body 9 x 11 x 14.4, barrel hole 6.5, centre pin 2.0, plug OD 5.5, insertion 9.5 (a `plug_envelope` cylinder) | Same Sky (ex CUI Devices) PJ-002A, 2025-03-11 |
| `jst-xh-header-top-entry` | JST XH 2.5 mm header: pitch, body 5.75 x 7, post 0.64, mated height 9.8, housing envelope | JST eXH datasheet pp. 1, 4, 5 |
| `jst-ph-header-top-entry` | JST PH 2.0 mm header: pitch, body 4.5 x 6, mated height 8, housing envelope | JST ePH datasheet pp. 1, 3 |
| `wurth-61300411121-pin-header-2-54` | 2.54 mm pin header: pitch, post 0.64, plastic 2.54, mating pin 6.0, tail 3.0, overall 11.54 | Würth WR-PHD 61300411121, rev 003.000, 2023-01-08 |
| `gct-usb4105-usb-c`, `wurth-614004134726-usb-a`, `dc-barrel-plug-5-5` | `proposed`, no numbers (below) | - |

Source URLs (all retrieved 2026-11-07, `facts`): `https://www.we-online.com/components/products/datasheet/<order code>.pdf`
for the Würth parts; `https://jp.sameskydevices.com/product/resource/pj-002a.pdf`;
`https://www.jst-mfg.com/product/pdf/eng/eXH.pdf` and `.../ePH.pdf`. None of these PDFs states a reuse
prohibition beyond a general suitability disclaimer (Würth) or a warranty/liability one (Same Sky).

## JST housing width, the formula

For n circuits the header's overall width is `B = (n-1) * pitch + edge_margin`: XH `(n-1) * 2.5 + 4.9`,
PH `(n-1) * 2.0 + 3.9`; the mating housing is `(n-1) * pitch + 4.8` (XH) and `+ 3.8` (PH). The test checks
the formula against the printed tables (XH 2 to 16 and 20 circuits, PH 2 to 16).

## Agreement with `agents/design_knowledge.CONNECTORS` (not modified)

Agree: the table's `min_mm` (the plug's shell) is not smaller than the receptacle's shell for USB-C,
micro-USB, mini and micro HDMI; HDMI A's min width 14.5 equals the shell's; the barrel jack's
`above_board_mm` 11.0 equals the PJ-002A's height and its 6.0 round minimum is above the 5.5 plug; the pin
header's 8.5 is within 0.04 of plastic 2.54 + mating pin 6.0.
Differ: HDMI A min height 5.0 is below this receptacle's shell height 5.55 (the table describes the plug's
shell, so not a contradiction); `above_board_mm` minus the datasheet height is +0.34 (USB-C 3.3 vs 2.96),
+0.2 (mini 3.5 vs 3.3) and +0.5 (micro 3.5 vs 3.0): the table is the taller, so a case built from it is safe.

## Not entered, and why

- **GCT USB4105 (the usual mid-mount USB-C): `proposed`.** Its drawing says it is confidential, copyright GCT,
  and must not be copied or disclosed without written consent; a source whose terms forbid reuse cannot be cited.
- **USB-A receptacle: `proposed`.** The Würth 614004134726 (upright) drawing was read, but its twenty unlabelled
  lengths in four views could not be told apart with certainty, and a wrong shell size is the failure this
  library prevents. Needs a horizontal part with a clearer drawing.
- **DC plug body: `proposed`.** Only the 5.5 outside diameter (in the PJ-002A sheet) is sourced.
- **Plug envelopes of USB-C, USB-A, micro-USB and HDMI.** The USB-IF and HDMI specs restrict reuse and no maker
  drawing of a plug was read; the port interfaces carry the receptacle's shell, not a plug overmould. A case
  opening is at least that outline plus clearance.
- **"5.5 x 2.1 mm" jack.** The PJ-002A (and PJ-102A) datasheets state a 2.0 mm centre pin; no alias claims 2.1.
- Molex (105017-0001, 105156) and Amphenol (10118194, 10029449) drawings: molex.com timed out and Amphenol
  answered 403; not retried with another client. Side-entry and SMT JST headers, longer pin headers: not read.

## Not verified

No value has a second source, so none is `verified`. Each figure of the Würth drawings was attributed to a view
and a physical meaning (shell width, depth, height) by eye; tolerances are the drawing's, or its stated general
tolerance where marked. The Mini HDMI sheet carries status PCN. No body, no kernel step, no live model run.
