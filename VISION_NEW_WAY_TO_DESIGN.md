# Vision 2: a new way to conceptualize designs

Status: **vision, nothing here is built or tested with users.** Written
2026-10-31. This is an open question, not a plan: the owner does not yet know what
the answer is, and neither does this note. It sets out a starting point and cheap
ways to find out.

## The goal

Find a new way to bring ideas to life. Word prompts are not good enough. The board
and canvas (`CANVAS_BOARD.md`) were one attempt.

## Why words fall short

Words are good at intent and constraints: "it must hold water", "M3 screws", "under
200 g". They are poor at form, proportion and spatial relationships. Often people
also do not know what they want until they see it, and no prompt fixes that.

The board helps with some of this, but it is still 2D, and it is still a
description of the part, not the part itself.

## The starting point: react, don't describe

Most people find it far easier to judge something in front of them than to describe
something that does not exist yet. So the user could work like a **director**:
Intuition CAD puts real options in front of them, they react, and each reaction narrows the
design.

Words stay useful for intent and constraints. They just stop carrying the whole job.

## Directions to explore

These are not mutually exclusive.

### Variant gallery

See several real alternatives of a part, then pick and mix: "this body with those
arms". Each one is a real solid that can be measured and exported, not a picture.

- **What exists:** recipes, `rewind_edit`, `kernel_pool.fork`, `delegate`'s
  `variant` job.
- **Why it might be quick:** once a part has a recipe, its numbers can be changed
  and rebuilt on a fork with **no model call**. `shadow.py` measured whole edits at
  about 1.3 s on a 3-entry recipe and 2.0 to 2.6 s on a 12-entry one.
- **Limit:** varying numbers cannot produce a truly different concept. Those need
  agents, which ties this to the agent tree (`VISION_AGENT_TREE.md`).
- **Unknown:** how to choose which numbers to vary so the options are meaningfully
  different, and how "pick and mix" works when two recipes don't line up.

### Start from the real thing

Photograph or scan what the part must work with (a motor, a shelf, a hand) and grow
the part around it. A lot of real design begins with something that already exists,
not a blank page.

- **What exists:** the reference photo, `parts_library`, `place_part`, `fit`.
- **Unknown:** how accurately real dimensions can be recovered from a photo or a
  phone scan. Nothing here has measured that.

### 3D blockout

Push rough labelled lumps around in 3D to set proportions, then have the agent turn
them into an engineered part. This is what sketching does in 2D, but it settles
proportions in three dimensions.

- **What exists:** the kernel's core operations, `hand_edit.py`'s move and rotate,
  and the app's part view. There is no way to create or drag shapes by hand yet.
- **Unknown:** whether it is quicker than describing, and what the agent keeps from
  a blockout and what it treats as loose.

### Point and talk

Speak while touching or dragging the part: "thicker here", "this should line up with
that". Speech carries the intent and the hand carries the location, so neither has
to do the other's job.

- **What exists:** face picking, `face_edit.py` (a picked face plus words, served
  with no model when the words are clear) and about 1 s per no-model turn.
- **Unknown:** speech input is not built, and dragging on the part is still open
  under MAX-51.

### Show the behaviour

Say what the part must do by showing it: drag the lid to where it should open, or
place the load it must carry. The part is designed around the motion or the load.

- **What exists:** joints and poses computed by the kernel, and collision checks.
- **Unknown:** this leans on physics (MAX-18, not started) for anything beyond motion
  and collisions.

## Where to start

**Start with the variant gallery.** It is the cheapest to try, because it needs no
model for the first version and reuses what is already built. It also tests the main
idea directly: does reacting to real options beat describing?

If that holds, the other directions are ways of feeding it. A scan gives it a
starting point, a blockout gives it proportions, and point and talk is how the user
reacts.

## How to find out

Each of these is a small test to run before committing to a direction.

1. **Gallery:** take one real part, generate six variants with no model, and show
   them to the owner. Do they feel like real choices? How long does it take to get
   to something they like, compared with typing?
2. **Fake it first:** for a direction that is costly to build, such as blockout or
   point and talk, try it by hand with a person playing the agent. If it doesn't feel
   better faked, it won't feel better built.
3. **Watch other people.** The owner knows Intuition CAD too well. Ask a few people who don't
   use CAD to bring an idea to life, and note what they reach for: their hands, a
   sketch, an object, a photo.

**What to measure:** time to a part the person is happy with, how many corrections it
took, and whether they would use it again. A way of working that demos well but is
slower than typing has failed.

## Open questions

1. Who is this for? A CAD user and someone who has never used CAD may want different
   things, and the answer changes every direction above.
2. Should the Mac remain the only surface? Scanning and pointing may suit a phone, a
   tablet or a headset better, and none of those exist for Intuition CAD.
3. Does the board stay? It could become the place where variants, scans and notes sit
   side by side, or it could be replaced. Nothing here decides that.
4. What is the first thing a new user does? A blank prompt box is the thing this vision
   is trying to get past, so something has to replace it.
