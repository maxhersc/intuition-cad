# Provider marks

The model switcher shows the maker's mark beside each model
(`Sources/AthenaApp/ProviderMark.swift`). A mark is a file here named for the
host the pipeline reports, lower-cased, letters and digits only:

| host (`provider.host`) | file |
|---|---|
| Anthropic | `anthropic.pdf` (or `.svg`, `.png`) |
| OpenAI | `openai.pdf` |
| Ollama | `ollama.pdf` |
| OpenRouter | `openrouter.pdf` |
| NVIDIA | `nvidia.pdf` |

`build-app.sh` copies this folder into the app. A host with no file shows a
monogram (its first letter) instead.

Rules for a file:

- **The vendor's own artwork**, from its published brand or press kit, used
  within that kit's terms. Do not redraw a mark from memory and do not trace
  one. Record where each file came from in the table below.
- **One colour, transparent background.** The switcher draws every mark as a
  template in the menu's own colour (light, dark, highlighted), so a
  multicolour mark must be supplied in its single-colour form.
- Prefer PDF or SVG; a PNG should be at least 42 px on its longer side
  (3x the 14 pt it is drawn at).

- **No background**: no square, circle or tile behind the mark. A file that
  has one is cut out (or not used).

## Releases

**A release build (`gui/build-app.sh --release`, so `gui/make-release.sh`) ships
none of these files**: the model switcher shows each host's letter instead.
Development builds ship them. Once a vendor has approved its mark in writing,
build the release with `SHIP_VENDOR_MARKS=1` and record the approval under
Sources.

## Sources

| file | source URL | retrieved | terms |
|---|---|---|---|
| `anthropic.svg` | Anthropic's press kit, `https://www.anthropic.com/press-kit` (redirects to a 26 MB zip, SHA-256 `c68ac92df86c825f95177e24016fcc9a8863a3fd4ca344fe6f0700b2c1e07151`), file `Anthropic logos/Anthropic logos/2 Anthropic symbol/SVG/Anthropic symbol - Slate.svg`, unaltered (two paths, no background, no script) | 2026-11-20 | [Anthropic Trademark Guidelines](https://www.anthropic.com/legal/trademark-guidelines): use of the logo only as Anthropic permits, in materials it approves, no implied sponsorship, no alteration of the supplied image. **Approval from Anthropic (marketing@anthropic.com) is NOT obtained**: ask before this ships in a release. |

## Not added, and why

- **OpenAI**: the brand page (`https://openai.com/brand/`) asks that the logo not
  be used without permission (partnercomms@openai.com); its "Download logos" link
  was not resolved.
- **NVIDIA**: its logo page says no use that is not authorised in writing.
- **Ollama**: no official brand page was found, only third-party icon sets.
