# Building a release

`gui/build-app.sh` makes an app that only works beside this checkout: it writes
the checkout's path and this Mac's `python3` into the app. `gui/make-release.sh`
makes one that runs on any Apple silicon Mac running macOS 26 or later, with
nothing installed. The person needs their own Anthropic key (Settings > Models)
and nothing else.

```
Athena.app/Contents/Resources/
    athena/    the Python half, copied by tools/stage_bundle.py and precompiled
    python/    a relocatable Python with requirements.txt installed
    kernel/    FreeCAD.app, Athena's CAD kernel
    THIRD_PARTY_NOTICES.md
```

The app finds them by where they are (`AppModel.bundledResource`,
`paths.py`, `kernel_client.find_kernel`). A development build is unchanged, and
what a person picks in Settings > General still wins. Everything the pipeline
writes goes to `~/Library/Application Support/Athena/` (`paths.runtime_dir`):
the app is sealed and nothing may be written into it.

## What you supply

The script takes no download on trust. Each is a URL plus the SHA-256 of the
file you checked, and it refuses a file that does not match.

| Variable | What |
|---|---|
| `PYTHON_URL`, `PYTHON_SHA256` | a [python-build-standalone](https://github.com/astral-sh/python-build-standalone) `install_only` tarball for `aarch64-apple-darwin`, the Python version the repo targets (3.14) |
| `FREECAD_URL`, `FREECAD_SHA256` | FreeCAD 1.1's macOS Apple-silicon disk image. Not needed with `--no-kernel`, but then the person has to supply a kernel themselves |
| `SIGN_ID` | `Developer ID Application: Your Name (TEAMID)`. Unset, everything is signed ad hoc |
| `NOTARY_PROFILE` | a profile from `xcrun notarytool store-credentials`. Needs `SIGN_ID` |

```bash
PYTHON_URL=... PYTHON_SHA256=... \
FREECAD_URL=... FREECAD_SHA256=... \
SIGN_ID="Developer ID Application: ..." NOTARY_PROFILE=athena-notary \
gui/make-release.sh
```

It builds the app, the Python, the pipeline and the kernel, signs inside out,
runs the bundled pipeline from a clean home to prove it starts and writes
nothing into the app, then builds `build/Athena-<version>.dmg`, signs and
notarizes it and writes its `.sha256`. `--no-dmg` stops after the app.

## What has and has not been checked

- **Checked** (`tests/test_bundle.py`, `tests/test_release_script.py`, on Linux):
  the staged tree starts from a read-only folder and writes only to the support
  folder; bytecode is never written into it; the script's refusals, layout,
  signing order and flags, against stand-ins for the Mac tools.
- **Not checked, because it needs a Mac and your Apple account:** that Swift
  compiles with the `Model.swift` / `Bridge.swift` change; that the real
  `codesign`, `hdiutil` and `notarytool` accept these arguments; that Apple
  notarizes the result (FreeCAD and Python each have many binaries; the
  entitlements in `Resources/release.entitlements` are the usual three and may
  need adjusting); that a cold start on a Mac that never had Athena works end to
  end. **Run it once and open the app on a second Mac before publishing.**
- **Not done:** an Intel build, a universal build, auto-update, a per-library
  licence audit (CAD_BACKEND.md section 2b rule 7; `THIRD_PARTY_NOTICES.md`
  names the three groups only), and the hosting: the image is large with the
  kernel in it, and this repository is private, so a GitHub release here is not
  a public link.
