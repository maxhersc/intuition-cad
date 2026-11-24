# Third-party software inside Intuition CAD.app

Intuition CAD carries three things it did not write. Each is a separate program or
library, kept in its own folder of the app so it can be replaced.

## FreeCAD (`Contents/Resources/kernel/`)

Intuition CAD's CAD kernel is an unmodified build of FreeCAD, started as a separate
process (`freecadcmd`, no window). FreeCAD is licensed under the GNU LGPL,
version 2 or later. Its source, and the source of the libraries it includes, is
published by the FreeCAD project: <https://github.com/FreeCAD/FreeCAD> and
<https://www.freecad.org>. You may replace the copy in `Contents/Resources/kernel`
with another FreeCAD 1.1 build, or point Intuition CAD at one with the
`AI_CAD_KERNEL` environment variable; Intuition CAD does not check or lock it.

## Python (`Contents/Resources/python/`)

A relocatable build of CPython, from the python-build-standalone project,
under the Python Software Foundation licence. The packages installed beside it
(`lib/python3.*/site-packages/`) each carry their own licence in a
`*.dist-info/` folder.

## Sparkle (`Contents/Frameworks/Sparkle.framework`)

The app updates itself with Sparkle, an open-source framework under the MIT
licence (<https://sparkle-project.org>). Its licence text, with its copyright
notices, is in `Contents/Resources/Sparkle-LICENSE.txt`.

## Intuition CAD itself

Intuition CAD's own code (`Contents/Resources/athena/` and the app) is not covered by
the licences above.

<!-- Release checklist (not shipped text): CAD_BACKEND.md section 2b rule 7 asks
for an audit of every library in the bundle and its licence before a release.
This file names the three groups; the per-library list is generated and
reviewed at release time. -->
