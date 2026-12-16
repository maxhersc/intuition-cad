# Release notes

One file per release, `<version>.md`: what a user of that version gains,
written for them (not a list of pull requests). `python3 tools/release.py
<version>` writes a draft here when the file is missing and refuses to
release while the draft line is still at the top. The release workflow
publishes the file, followed by the install and try commands for that
version, as the release's text on maxhersc/intuition-cad. See RELEASING.md.
