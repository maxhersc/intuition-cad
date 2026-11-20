"""mentions.py — what @ in the Mac app's message box becomes for the lead.

What is load-bearing:

  * NOTHING OUTSIDE THE PROJECT FOLDER IS EVER OPENED. The mention list is a
    JSON line from another process, so `..`, an absolute path and a symlink
    out of the folder are each refused — the file's text must not appear.
  * A FAILURE IS A NOTE. A deleted file, or a design with no project folder,
    gives one line saying so and leaves the rest of the message intact.
  * SIZE IS BOUNDED. One file and the sum of them are capped, because the
    lead keeps the message in its history.
  * THE BRIDGE DOES IT. Every unit check here passes with the call in
    `gui_bridge._run` deleted, so the last section drives the real `Bridge`
    with a scripted `handle_input` and reads what the lead is handed.
"""

import os
import struct
import tempfile
import zlib
from pathlib import Path

from _harness import check, report, section

import mentions  # noqa: E402 — _harness puts the repo on sys.path

def tiny_png() -> bytes:
    """A real 1x1 PNG, so the bridge's own image check passes it."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"IEND", b""))


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    project = tmp / "Brackets"
    project.mkdir()
    (project / "notes.txt").write_text("make it 3 mm thick\n", encoding="utf-8")
    (project / "sub").mkdir()
    (project / "sub" / "spec.md").write_text("# spec\nhole at 10 mm\n", encoding="utf-8")
    (project / "ref.png").write_bytes(tiny_png())
    (project / "part.step").write_bytes(b"ISO-10303-21;")
    (project / "blob.bin").write_bytes(b"abc\x00def")
    outside = tmp / "secret.txt"
    outside.write_text("TOP SECRET", encoding="utf-8")
    (project / "link.txt").symlink_to(outside)

    # ──────────────────────────────────────────────────────────────────────
    section("parts and files become lines the lead can read")

    got = mentions.resolve([{"kind": "part", "name": "Base"},
                            {"kind": "file", "path": "notes.txt"},
                            {"kind": "file", "path": "sub/spec.md"}], project)
    check("a part is named, led by the token the sentence carries",
          "- [part Base]:" in got.text, got.text)
    check("a small text file is inlined", "make it 3 mm thick" in got.text)
    check("a file in a subfolder is inlined, led by its relative path as a token",
          "[file sub/spec.md]" in got.text and "hole at 10 mm" in got.text)
    check("the block is introduced as what the user attached",
          got.text.lstrip().startswith("[The user attached these to their message"))
    check("nothing to report", got.notes == [], got.notes)
    check("no mentions, no text", mentions.resolve([], project).text == ""
          and mentions.resolve(None, project).text == ""
          and mentions.resolve("junk", project).text == "")

    pic = mentions.resolve([{"kind": "file", "path": "ref.png"}], project)
    check("a picture becomes the reference photo", pic.image == (project / "ref.png").resolve())
    step = mentions.resolve([{"kind": "file", "path": "part.step"}], project)
    check("a STEP file is named, never read", "STEP file" in step.text and "ISO-10303" not in step.text)
    binary = mentions.resolve([{"kind": "file", "path": "blob.bin"}], project)
    check("a binary file is named, never read", "not readable as text" in binary.text)
    folder = mentions.resolve([{"kind": "folder", "path": "sub"}], project)
    check("a folder lists what is inside", "spec.md" in folder.text, folder.text)

    # ──────────────────────────────────────────────────────────────────────
    section("nothing outside the project folder is opened")

    for label, path in (("a .. path", "../secret.txt"),
                        ("an absolute path", str(outside)),
                        ("a symlink out of the folder", "link.txt")):
        got = mentions.resolve([{"kind": "file", "path": path}], project)
        check(f"{label} is refused", "TOP SECRET" not in got.text and got.notes, (got.text, got.notes))
    got = mentions.resolve([{"kind": "folder", "path": ".."}], project)
    check("a folder above the project is refused", "Brackets" not in got.text and got.notes)
    got = mentions.resolve([{"kind": "file", "path": "notes.txt"}], None)
    check("with no project folder a file is a note, not a read",
          "make it 3" not in got.text and got.notes and "no project folder" in got.notes[0], got.notes)
    got = mentions.resolve([{"kind": "part", "name": "Base"}], None)
    check("a part needs no project", "- [part Base]:" in got.text and not got.notes)

    # ──────────────────────────────────────────────────────────────────────
    section("a failure is a note; the rest still resolves")

    got = mentions.resolve([{"kind": "file", "path": "gone.txt"},
                            {"kind": "file", "path": "notes.txt"}], project)
    check("a deleted file is one note", len(got.notes) == 1 and "gone.txt" in got.notes[0], got.notes)
    check("the others still resolve", "make it 3 mm thick" in got.text)
    check("malformed entries are skipped",
          mentions.resolve([5, {"kind": "wat"}, {"kind": "part"}, {"kind": "part", "name": "A"}],
                           project).text.count("- [part A]") == 1)
    got = mentions.resolve([{"kind": "part", "name": "A"}] * 3, project)
    check("a repeat is listed once", got.text.count("- [part A]") == 1)

    # ──────────────────────────────────────────────────────────────────────
    section("size is bounded")

    (project / "big.txt").write_text("x" * 50_000, encoding="utf-8")
    got = mentions.resolve([{"kind": "file", "path": "big.txt"}], project)
    check("one file is cut to the per-file limit",
          len(got.text) < mentions.MAX_FILE_CHARS + 400 and "cut short" in got.text, len(got.text))
    (project / "huge.txt").write_text("y" * (mentions.MAX_READ_BYTES + 1), encoding="utf-8")
    got = mentions.resolve([{"kind": "file", "path": "huge.txt"}], project)
    check("a file over the read limit is not read", "yyyy" not in got.text)
    names = []
    for n in range(5):
        (project / f"f{n}.txt").write_text(str(n) * 5000, encoding="utf-8")
        names.append({"kind": "file", "path": f"f{n}.txt"})
    got = mentions.resolve(names, project)
    check("many files together stay under the total limit",
          len(got.text) < mentions.MAX_TOTAL_CHARS + 1500, len(got.text))
    check("a file the budget has no room for is named and left out",
          "left out" in got.text, got.text[-300:])
    many = [{"kind": "part", "name": f"P{n}"} for n in range(mentions.MAX_MENTIONS + 5)]
    got = mentions.resolve(many, project)
    check("more than the limit are dropped, with a note",
          got.text.count("- [part") == mentions.MAX_MENTIONS and got.notes)

    # ──────────────────────────────────────────────────────────────────────
    section("references sit in the sentence, so the lead is told how to read them")

    check("each kind has ONE spelling in the sentence",
          [mentions.token(k, "x y") for k in mentions.KINDS]
          == ["[part x y]", "[file x y]", "[folder x y]", "[photo x y]", "[marked x y]", "[board x y]", "[component x y]"])
    got = mentions.resolve([{"kind": "marked", "name": "render 2"}], None)
    check("a marked render says which page of the marked-up picture it is, no project needed",
          "- [marked render 2]:" in got.text and "VIEW 2" in got.text and "marks" in got.text
          and not got.notes, got.text)
    got = mentions.resolve([{"kind": "marked", "name": "Roof view"}], None)
    check("a marked render the user named is told by the sheet's own caption, its name in capitals",
          '- [marked Roof view]:' in got.text and '"ROOF VIEW"' in got.text and "VIEW 1" not in got.text, got.text)
    got = mentions.resolve([{"kind": "marked", "name": "render 2"},
                            {"kind": "marked", "name": "render 2"}], None)
    check("the same marked render twice is told once", got.text.count("- [marked render 2]") == 1)
    got = mentions.resolve([{"kind": "photo", "name": "ref.png"}], None)
    check("the photo is described as the reference photo, no project needed",
          "- [photo ref.png]:" in got.text and "reference photo" in got.text and not got.notes, got.text)
    got = mentions.resolve([{"kind": "part", "name": "Lid"}], None)
    check("the block says the tokens are where the user pointed, in place",
          "[kind name]" in got.text and "in place" in got.text, got.text)
    check("and tells the lead the other agents do not see it",
          "other agents do not see" in got.text)
    # Every entry is led by the token the sentence carries, so the two can be
    # matched: that is what the whole inline design rests on.
    many = mentions.resolve([{"kind": "part", "name": "Base Plate"},
                             {"kind": "file", "path": "notes.txt"},
                             {"kind": "folder", "path": "sub"},
                             {"kind": "photo", "name": "ref.png"}], project)
    for kind, name in (("part", "Base Plate"), ("file", "notes.txt"),
                       ("folder", "sub"), ("photo", "ref.png")):
        check(f"a {kind} entry is led by {mentions.token(kind, name)}",
              f"- {mentions.token(kind, name)}" in many.text, many.text)

    # ──────────────────────────────────────────────────────────────────────
    section("the bridge hands the lead the resolved text")

    os.environ.setdefault("NVIDIA_API_KEY", "nvapi-test")
    import gui_bridge  # noqa: E402
    import llm  # noqa: E402
    import pipeline  # noqa: E402

    # The bridge copies a reference photo to this path; not into the repo.
    llm.REFERENCE_PATH = tmp / "reference_photo.png"

    seen: dict = {}

    def fake_handle(text, history, reference_image=None, session=None):
        seen["text"], seen["image"] = text, reference_image
        return None

    sent: list = []
    bridge = gui_bridge.Bridge.__new__(gui_bridge.Bridge)
    bridge.send = lambda kind, **kw: sent.append((kind, kw))
    bridge.keep_awake = False
    bridge.keeper = type("K", (), {"start": lambda s: None, "stop": lambda s: None})()
    bridge.sink = lambda ev: None
    bridge._export_to_project = lambda session: None
    bridge._timeline = None
    bridge._run_dirs = []
    bridge._project = None
    bridge.session = bridge.worker = None
    real = pipeline.handle_input
    pipeline.handle_input = fake_handle
    try:
        bridge._run("s1", "make [file notes.txt] real", None, [], False, str(project),
                    [{"kind": "file", "path": "notes.txt"}, {"kind": "file", "path": "ref.png"},
                     {"kind": "file", "path": "../secret.txt"}])
    finally:
        pipeline.handle_input = real
    check("the lead reads the user's words first", seen.get("text", "").startswith("make [file notes.txt] real"),
          seen.get("text"))
    check("and the file's contents after", "make it 3 mm thick" in seen.get("text", ""))
    check("a mentioned picture reaches the lead as the reference photo", seen.get("image") is not None)
    check("the refused path is a notice, not a crash",
          any(k == "notice" and "secret.txt" in kw.get("text", "") for k, kw in sent), sent)
    check("the run still finished", any(k == "finished" for k, _ in sent))

    # ──────────────────────────────────────────────────────────────────────
    section("a project board, @-mentioned, is told in words")

    board = {"format": 1, "items": [
        {"id": "a", "kind": "note", "x": 0, "y": 0, "w": 200, "h": 120, "text": "M3 inserts, not screws"},
        {"id": "b", "kind": "note", "x": 300, "y": 0, "w": 200, "h": 120, "text": "Fits a 120 mm fan"}],
        "links": [{"id": "l", "from": "a", "to": "b"}]}
    got = mentions.resolve([{"kind": "board", "name": "Mounting", "board": board}], project)
    check("a board is named by its token", "- [board Mounting]:" in got.text, got.text)
    check("its notes are in the words", "M3 inserts, not screws" in got.text and "120 mm fan" in got.text)
    check("the lead is told it is words, not a picture", "not attached" in got.text)
    got = mentions.resolve([{"kind": "board", "name": "Empty", "board": {"format": 1, "items": []}}], project)
    check("an empty board is a note, not a line", got.text == "" and any("Empty" in n for n in got.notes), got.notes)
    got = mentions.resolve([{"kind": "board", "name": "Odd", "board": {"format": 9, "items": []}},
                            {"kind": "board", "name": "Gone"}], project)
    check("a board of another format, or none sent, is a note", got.text == "" and len(got.notes) == 2, got.notes)
    big = {"format": 1, "items": [{"id": str(n), "kind": "note", "x": n * 210, "y": 0, "w": 200, "h": 120,
                                   "text": "word " * 30} for n in range(40)], "links": []}
    got = mentions.resolve([{"kind": "board", "name": "Big", "board": big}], project)
    check("a big board is bounded", len(got.text) < mentions.MAX_FILE_CHARS + 600, len(got.text))

    # ──────────────────────────────────────────────────────────────────────
    section("comments pinned on the part are a block of their own")

    pin = {"kind": "comment", "n": 2, "text": "make   this wall\nthicker", "at_mm": [10, 2.55, -3], "body": "Lid"}
    got = mentions.resolve([pin], project)
    check("a comment alone is still said", "comment 2 on 'Lid' at (10.0, 2.5" in got.text and
          "make this wall thicker" in got.text, got.text)
    check("it is no @-reference, so the reference header is absent", "attached these" not in got.text)
    got = mentions.resolve([{"kind": "part", "name": "Lid"}, pin], project)
    check("beside a reference both blocks are there",
          "- [part Lid]:" in got.text and "pinned comments" in got.text)
    got = mentions.resolve([{"kind": "comment", "text": "", "at_mm": [0, 0, 0]},
                            {"kind": "comment", "text": "x", "at_mm": [0, 0]},
                            {"kind": "comment", "text": "x", "at_mm": [0, float("nan"), 0]},
                            {"kind": "comment", "text": "x", "at_mm": [True, 0, 0]}], project)
    check("a comment with no words or no place is a note each", got.text == "" and len(got.notes) == 4, got.notes)
    many = [{"kind": "comment", "text": f"c{n}", "at_mm": [n, 0, 0]} for n in range(mentions.MAX_COMMENTS + 5)]
    got = mentions.resolve(many + [{"kind": "part", "name": "Lid"}], project)
    check("comments are capped and say so, without costing a reference its place",
          got.text.count("- comment ") == mentions.MAX_COMMENTS and "- [part Lid]:" in got.text
          and any("first" in n for n in got.notes), got.notes)
    got = mentions.resolve([{"kind": "comment", "text": "y" * 5000, "at_mm": [0, 0, 0]}], project)
    check("one comment is bounded", len(got.text) < mentions.MAX_COMMENT_CHARS + len(mentions.COMMENT_HEADER) + 100)

raise SystemExit(report(min_checks=53))
