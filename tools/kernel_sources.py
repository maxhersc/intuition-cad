"""The packages in the slim kernels, and the source that has to go beside them.

    python3 tools/kernel_sources.py <folder of kernel .tar.xz files> <output folder>

FreeCAD's release is made of conda-forge packages at the exact versions its own
`package/rattler-build/pixi.lock` names. For each slim kernel (`tools/slim_kernel.py`) this
works out which of them its files came from (each package lists its files), writes that list
with each licence into the archive's `THIRD_PARTY.txt` (the one file it changes), and
fetches the source of every package whose licence asks for it (GPL, LGPL), from where and
with the checksum conda-forge built it from, with conda-forge's build recipe and patches.

Needs Python 3.14 (zstd) and pyyaml. Nothing is published here.
"""
from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
import zipfile
from compression import zstd
from pathlib import Path

import yaml

RELEASE = "1.1.4"
LOCK = f"https://raw.githubusercontent.com/FreeCAD/FreeCAD/{RELEASE}/package/rattler-build/pixi.lock"
SUBDIR = {"macos-arm64": "osx-arm64", "macos-x86_64": "osx-64", "linux-x86_64": "linux-64",
          "linux-aarch64": "linux-aarch64", "windows-x86_64": "win-64"}
#: What is ours or FreeCAD's rather than a package's.
OURS = ("THIRD_PARTY.txt", "LICENSES/")
ABOUT = f"""The source of the GPL and LGPL parts of the intuition-cad-kernel archives on this page.

FreeCAD {RELEASE} itself: freecad_source_{RELEASE}.tar.gz, FreeCAD's own source archive.
The rest are the packages FreeCAD's release is made of, each with the source it was built
from, and in conda-forge/ the build recipe and patches.
"""
#: Qt's whole source is 900 MB; the kernels carry only libraries of its qtbase module.
OCCT = "https://github.com/Open-Cascade-SAS/OCCT/archive/refs/tags/V{0}.tar.gz"
QTBASE = "https://download.qt.io/archive/qt/{0}/{1}/submodules/qtbase-everywhere-src-{1}.tar.xz"


def get(url: str, span: tuple[int, int] | None = None) -> bytes:
    asked = urllib.request.Request(url, headers={"User-Agent": "kernel-sources"})
    if span:
        asked.add_header("Range", f"bytes={span[0]}-{span[1]}")
    for tries in range(6):
        try:
            with urllib.request.urlopen(asked, timeout=45) as answer:
                return answer.read()
        except OSError:
            if tries == 5:
                raise
    raise AssertionError


class Remote(io.RawIOBase):
    """A file on the web, read in pieces: only a package's own notes are wanted."""

    def __init__(self, url: str):
        self.url, self.at, self.whole = url, 0, None
        for tries in range(6):
            try:
                head = urllib.request.Request(url, method="HEAD")
                with urllib.request.urlopen(head, timeout=45) as a:
                    self.size, self.url = int(a.headers["Content-Length"]), a.url
                return
            except OSError:
                if tries == 5:
                    raise

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.at

    def seek(self, to, whence=0):
        self.at = to + (0, self.at, self.size)[whence]
        return self.at

    def readinto(self, into):
        if self.at >= self.size:
            return 0
        end = min(self.at + len(into), self.size)
        got = self.whole[self.at:end] if self.whole else get(self.url, (self.at, end - 1))
        if len(got) > end - self.at:      # a server that does not do pieces sent it all
            self.whole = got
            got = got[self.at:end]
        into[:len(got)] = got
        self.at += len(got)
        return len(got)


def notes(url: str) -> dict:
    """A conda package's name, version, licence, file list and recipe."""
    if url.endswith(".conda"):
        with zipfile.ZipFile(io.BufferedReader(Remote(url), 1 << 16)) as z:
            inner = next(n for n in z.namelist() if n.startswith("info-"))
            tar = tarfile.open(fileobj=io.BytesIO(zstd.decompress(z.read(inner))))
    else:
        tar = tarfile.open(fileobj=io.BytesIO(get(url)))
    texts = {m.name: tar.extractfile(m).read() for m in tar.getmembers()
             if m.isfile() and m.name.startswith("info/")}
    index = json.loads(texts["info/index.json"])
    return {"url": url, "name": index["name"], "version": index["version"],
            "licence": index.get("license") or "not stated",
            "files": [p["_path"] for p in json.loads(texts["info/paths.json"])["paths"]],
            "recipe": {n.removeprefix("info/"): b for n, b in texts.items()
                       if n.startswith("info/recipe/")}}


def places(path: str, windows: bool) -> str:
    """Where FreeCAD's release puts a package's file, lower case."""
    path = path.lower()
    if not windows:
        return path
    return path.removeprefix("library/") if path.startswith("library/") else "bin/" + path


def sources(pkg: dict) -> list[tuple[list[str], str]]:
    """What the package was built from, out of its recipe: (addresses, checksum) each."""
    if "recipe/rendered_recipe.yaml" in pkg["recipe"]:
        found = yaml.safe_load(pkg["recipe"]["recipe/rendered_recipe.yaml"])["recipe"]["source"]
    else:
        found = yaml.safe_load(pkg["recipe"]["recipe/meta.yaml"])["source"]
    out = []
    for one in found if isinstance(found, list) else [found]:
        if one.get("url"):
            urls = one["url"] if isinstance(one["url"], list) else [one["url"]]
            out.append((urls, one.get("sha256") or one.get("md5") or ""))
    return out


def main() -> int:
    kernels, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    lock = get(LOCK).decode()
    urls = sorted(set(re.findall(r"https://conda\.anaconda\.org/\S+?\.(?:conda|tar\.bz2)", lock)))
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        packages = list(pool.map(notes, urls))
    print(f"{len(packages)} packages read")
    needed: dict[tuple[str, str], dict] = {}
    used_by = collections.defaultdict(set)
    for archive in sorted(kernels.rglob("intuition-cad-kernel-*.tar.xz")):
        plat = archive.name.split(f"{RELEASE}-")[1].removesuffix(".tar.xz")
        windows = plat.startswith("windows")
        prefix = {"m": "FreeCAD.app/Contents/Resources/", "l": "squashfs-root/usr/", "w": ""}[plat[0]]
        with tarfile.open(archive) as tar:
            members = [m.name.removeprefix("./") for m in tar.getmembers() if not m.isdir()]
        kept = {n.removeprefix(prefix).lower() for n in members}
        rows, seen = [], set()
        for p in packages:
            if p["url"].split("/")[-2] not in (SUBDIR[plat], "noarch"):
                continue
            mine = {places(f, windows) for f in p["files"]}
            if "/noarch/" in p["url"]:
                mine |= {f"lib/python3.11/{f}" for f in mine} | {f"bin/lib/{f}" for f in mine}
            if kept & mine:
                seen |= kept & mine
                rows.append(p)
                if "GPL" in p["licence"]:
                    needed[(p["name"], p["version"])] = p
                    used_by[(p["name"], p["version"])].add(plat)
        binaries = [n for n in sorted(kept - seen) if re.search(r"\.(so|dll|pyd|dylib|exe)", n)]
        print(f"{plat}: {len(kept)} files, {len(rows)} packages; {len(kept - seen)} files in none; "
              f"binaries: {binaries}")
        table = "\n".join(f"{p['name']} {p['version']}\n    licence: {p['licence']}\n"
                          f"    built by: {p['url']}" for p in sorted(rows, key=lambda p: p["name"]))
        if not (out / archive.name).exists():
            relist(archive, out / archive.name, table)
    # one archive for the packages made from the same source (gcc's four)
    groups = collections.defaultdict(list)
    for key, p in sorted(needed.items()):
        groups[json.dumps(sources(p))].append(p)
    lines, short = [], 0
    for made in groups.values():
        text, whole = source(made, sorted(set().union(*(used_by[(p["name"], p["version"])]
                                                        for p in made))), out)
        lines.append(text)
        short += not whole
    (out / "SOURCES.txt").write_text(ABOUT + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(lines)} source archives, {short} incomplete")
    return 1 if short else 0


def relist(archive: Path, to: Path, table: str) -> None:
    """The same archive with the package list in its THIRD_PARTY.txt; no other byte of any
    file differs."""
    text = (
        "This folder is part of FreeCAD's own release, with files left out and none changed\n"
        "(tools/slim_kernel.py in github.com/maxhersc/intuition-cad). FreeCAD is LGPL-2.1-or-\n"
        "later; gmsh and CalculiX (ccx) are GPL-2.0-or-later and are run as separate\n"
        "programs. The licence texts are in LICENSES/. The source of FreeCAD and of every\n"
        "GPL and LGPL package below is published beside this archive, listed in SOURCES.txt:\n"
        f"https://github.com/maxhersc/intuition-cad/releases/tag/kernel-{RELEASE}\n\n"
        "The packages the files here come from, each with its licence and the conda-forge\n"
        "build that made it:\n\n" + table + "\n").encode()
    with tarfile.open(archive) as old, tarfile.open(to, "w:xz", preset=9) as new:
        for m in old:
            if m.name.endswith("THIRD_PARTY.txt"):
                m.size = len(text)
                new.addfile(m, io.BytesIO(text))
            else:
                new.addfile(m, old.extractfile(m) if m.isreg() else None)


def source(made: list[dict], plats: list[str], out: Path) -> tuple[str, bool]:
    """One archive with what the packages were built from and how; and whether it is whole."""
    name, version = made[0]["name"], made[0]["version"]
    to = out / f"source-{name}-{version}.tar"
    lines = ["", to.name, *(f"    for: {p['name']} {p['version']}, {p['licence']}" for p in made),
             f"    in: {', '.join(plats)}"]
    wanted = sources(made[0])
    if name.startswith("qt6"):
        wanted = [([QTBASE.format(version.rsplit(".", 1)[0], version)], "")]
    if name == "occt":      # the recipe's own server is gone; the same tag, from its makers
        wanted = [([OCCT.format(version.replace(".", "_"))], "")]
    whole = bool(wanted)
    with tarfile.open(to, "w") as tar:
        for p in made:
            for path, body in p["recipe"].items():
                info = tarfile.TarInfo(f"conda-forge/{p['name']}/{path}")
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
        for addresses, stated in wanted:
            for address in addresses:
                try:
                    body = get(address)
                except OSError as exc:
                    print(f"{address}: {exc}")
                    continue
                kind = hashlib.md5 if len(stated) == 32 else hashlib.sha256
                if stated and kind(body).hexdigest() != stated:
                    print(f"{address}: not the file the recipe names")
                    continue
                info = tarfile.TarInfo(address.split("?")[0].rsplit("/", 1)[1])
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
                lines.append(f"    from: {address}\n    sha256: {hashlib.sha256(body).hexdigest()}")
                break
            else:
                whole = False
                lines.append(f"    MISSING: {addresses}")
    return "\n".join(lines), whole


if __name__ == "__main__":
    raise SystemExit(main())
