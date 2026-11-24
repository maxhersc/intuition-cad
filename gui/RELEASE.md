# Building a release

`gui/build-app.sh` makes an app that only works beside this checkout: it writes
the checkout's path and this Mac's `python3` into the app. `gui/make-release.sh`
makes one that runs on any Apple silicon Mac running macOS 26 or later, with
nothing installed. The person needs their own Anthropic key (Settings > Models)
and nothing else.

```
Intuition CAD.app/Contents/Resources/
    athena/    the Python half, copied by tools/stage_bundle.py and precompiled
    python/    a relocatable Python with requirements.txt installed
    kernel/    FreeCAD.app, Intuition CAD's CAD kernel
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
nothing into the app, then builds `build/Intuition-CAD-<version>.dmg`, signs and
notarizes it and writes its `.sha256`. `--no-dmg` stops after the app.

## Where to build it

**Not in a folder that iCloud, Dropbox or the like syncs** (on a Mac with iCloud
Drive's Desktop and Documents switched on, that is `~/Desktop` and
`~/Documents`, so a checkout there too). The service puts Finder information on
the app's folders as fast as it can be removed, and a bundle that has it can
neither be signed nor verified ("resource fork, Finder information, or similar
detritus not allowed"; found on the first real run). Set `ATHENA_BUILD_DIR` to
an absolute path outside one, for example:

```bash
ATHENA_BUILD_DIR=~/Library/Caches/Athena-release gui/make-release.sh
```

The app, the downloads' cache and the disk image all go there. Leave about 8 GB free there: the app is 3 GB, the image
builds a second, uncompressed copy of it (the staging copy is an APFS clone and
costs almost nothing) and ends at about 825 MiB. A full disk makes `hdiutil`
fail with "No space left on device" and nothing else. The same goes for
where you copy the finished app to try it.

## Inputs used for the first real run (2026-11-22)

| | |
|---|---|
| `PYTHON_URL` | `https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.14.10%2B20261110-aarch64-apple-darwin-install_only.tar.gz` |
| `PYTHON_SHA256` | `42031ed5f0d38777335252c8c77d64708c8010dd67c128246bdec25000672666` |
| `FREECAD_URL` | `https://github.com/FreeCAD/FreeCAD/releases/download/1.1.4/FreeCAD_1.1.4-macOS-arm64-py311.dmg` |
| `FREECAD_SHA256` | `071343b4abb70492b75c973f41eaf1d2528f9b9c7ea018d22a4f46ae14d27ac0` |

Both hashes were computed on the downloaded files and agree with the digests
GitHub publishes for those assets. FreeCAD's own Python is 3.11, the bundled
one 3.14: they are two interpreters, and the release precompiles for each.

## Vendor marks

A release leaves out the model switcher's vendor marks (`gui/Resources/Logos/`),
because Anthropic's approval to ship its mark is not obtained: the switcher shows
each host's letter instead. Once a vendor has approved in writing, build with
`SHIP_VENDOR_MARKS=1 gui/make-release.sh` and record it in that folder's README.

## Updates

The app updates itself with [Sparkle](https://sparkle-project.org) (MIT). About
once a day it reads a small feed, `appcast.xml`, from the releases repo; when the
feed names a newer build it shows Sparkle's window, downloads the disk image,
checks the signature on it against a key built into the app, replaces itself and
relaunches. An update Sparkle installs is not quarantined, so macOS does not show
the "can't verify" warning again: that warning only happens at the first install.
There is also **Intuition CAD > Check for Updates…** and a row in Settings >
General.

Nothing is looked up until the app has an address and a key. Until
`gui/update.conf` is filled in, a release builds without them and Settings says
the build has no update feed.

**One-time setup (on your Mac, no cost):**

1. Download Sparkle's release archive (`Sparkle-2.x.tar.xz`) from
   <https://github.com/sparkle-project/Sparkle/releases> and unpack it somewhere
   it can stay, e.g. `~/Sparkle`. It holds `bin/generate_keys` and `bin/sign_update`.
2. Run `~/Sparkle/bin/generate_keys`. It puts the signing key in your login
   Keychain and prints the **public** key. (`generate_keys -p` prints it again.)
3. **Back up the private key now**: `~/Sparkle/bin/generate_keys -x ~/sparkle-private.key`,
   keep that file in a password manager, then delete it from disk. If the key is
   lost, no update you publish will be accepted, so everyone would have to
   reinstall by hand; if it leaks, anyone can push an update to your users.
4. In `gui/update.conf`, put the public key from step 2 in `SU_PUBLIC_ED_KEY`.
   The other two are already set, for the public releases-only repo
   **`maxhersc/intuition-cad`** (it holds only the finished app and the feed, never
   source): `SU_FEED_URL` is
   `https://github.com/maxhersc/intuition-cad/releases/latest/download/appcast.xml`
   and `UPDATE_DOWNLOAD_URL` is
   `https://github.com/maxhersc/intuition-cad/releases/download/v{version}/Intuition-CAD.dmg`
   (`{version}` stands for `VERSION`). Until the key is there `make-release.sh`
   refuses to build a release, on purpose: the FIRST release must carry the key.

**Every release:**

1. In `gui/version.conf`, raise `BUILD_NUMBER` (a whole number that must go up
   every release, or nobody is offered the update) and set `VERSION`.
2. `SPARKLE_SIGN_UPDATE=~/Sparkle/bin/sign_update gui/make-release.sh`
   (plus the inputs above). Optional: `RELEASE_NOTES="plain text"` for the update window.
3. Create a release tagged `v<VERSION>` in the releases repo, attach everything in
   `build/upload/` (`Intuition-CAD.dmg`, `Intuition-CAD.dmg.sha256`, `appcast.xml`)
   and make it the **latest** release. The feed address follows the latest
   release, so it must contain the appcast.

The script refuses to publish an update when the configuration is half filled in,
when the app was built without the feed and key, when the build number is not a
whole number, or when `sign_update` is missing.

**Know before the first one:** the first build that contains Sparkle has to be
installed by hand (the website's button or Terminal command): earlier builds have
no updater. Updates start from the build after it. **Test it with two versions
before telling anyone**: install version N, publish N+1, and watch N offer it.

## What has and has not been checked

- **Checked for updates, on Linux** (`tests/test_appcast.py`,
  `tests/test_release_script.py`): the appcast generator (its refusals, and
  well-formed output parsed back with an XML parser), the upload folder, the
  appcast the release script writes, Sparkle's helper bundle being signed before
  its framework and the app, and every way the update configuration can be wrong.
- **Checked for updates on a Mac, 2026-11-24, with a throwaway key**: the Swift
  compiles against Sparkle 2.10.1 (SwiftPM puts `Sparkle.framework` in
  `.build/out/Products/Release`, which `.build/release` points to); the app, ad hoc
  signed, loads it from `Contents/Frameworks`; and a real update from version 0.90
  (build 90) to 0.91 (build 91), served from a local web server: Sparkle offered
  0.91 by itself at launch, showed the release notes, downloaded it, verified the
  EdDSA signature, extracted it, installed over the ad hoc signed app and relaunched
  it. Afterwards `codesign --verify --deep --strict` passed, there was no
  quarantine attribute, Settings said 0.91 (91), and Check for Updates (the menu and
  Settings' Check Now) said it was up to date. So Sparkle does accept and replace an
  ad hoc signed app. For that test only, the two builds carried a different bundle
  id and `NSAllowsLocalNetworking` (plain http to localhost), and `tools/make_appcast.py`
  allowed `http://localhost`; none of that is in the repo (a real feed must be
  https). The test builds were `--no-kernel`.
- **Not checked for updates:** a Developer ID signed and notarized app (hardened
  runtime, the entitlements file on Sparkle's helpers, and Sparkle's library
  validation), an update from a real https release, and the production key.
  Sparkle's Downloader helper is used only by sandboxed apps, which this is not.
- **The first time `sign_update` reads a key from the Keychain, macOS asks to allow
  it**: click Always Allow. Run non-interactively it refuses ("You've cancelled the
  request to read the key from the Keychain"); `sign_update --ed-key-file <file>`
  (the file `generate_keys -x` writes) signs without that prompt, and
  `SPARKLE_SIGN_UPDATE` may be a small script that passes it.
- **Checked on Linux** (`tests/test_bundle.py`, `tests/test_release_script.py`):
  the staged tree starts from a read-only folder and writes only to the support
  folder; the script's refusals, layout, signing order and flags, against
  stand-ins for the Mac tools.
- **Checked on a Mac, 2026-11-22, ad hoc signed, by running it**: Swift builds and its tests pass (one failure, in
  `SidebarRowTests`, is in a file this work does not touch); the real
  `codesign`, `hdiutil` and Finder arrangement accept the script's arguments
  after the fixes in its history; the bundled Python starts the bundled
  FreeCAD through `llm.get_fusion_state()`; the app opened from a folder outside
  the checkout shows its own Python and pipeline in Settings > General, starts
  its own kernel, runs Design > Run a Demo Design, makes
  `~/Library/Application Support/Athena/run`, and `codesign --verify --deep
  --strict` still passes after all that. The smoke test in the script checks the
  same seal AFTER the kernel has run, which is what found that the kernel's log
  and bytecode were being written into the app.
- **Not checked, because it needs your Apple account or a second Mac:** that
  Apple notarizes the result (FreeCAD and Python each have many binaries; the
  entitlements in `Resources/release.entitlements` are the usual three and have
  never been through the hardened runtime: only ad hoc signing was run); that a
  cold start on a Mac that never had Intuition CAD works end to end, with the
  Gatekeeper dialog a download brings; a real design with a model key.
- **Not done:** an Intel build, a universal build, a per-library
  licence audit (CAD_BACKEND.md section 2b rule 7; `THIRD_PARTY_NOTICES.md`
  names the three groups only), and the hosting: the image is large with the
  kernel in it, and this repository is private, so a GitHub release here is not
  a public link.
