"""Find the folders and files to document, and decide how each file can be read."""
from __future__ import annotations

import fnmatch
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import convert, files, okf, readme

IGNORE_FILE = ".recursive-researchignore"
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "site-packages", "target", "dist", "build",
             "vendor", "bower_components"}
SKIP_FILES = {"thumbs.db", "desktop.ini"}
SECRET_FILES = ["*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk", "*.env",
                "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "credentials*", "secrets*", "secret.*",
                "client_secret*", "service-account*.json", "service_account*.json", "passwords*"]
NOTES = {"secret": "Looks like it holds secrets, so it was not read.", "binary": "Not a text file. Not read."}
CLOUD_NOTE = "Only in the cloud, not downloaded to this computer. Not read."
MAX_TEXT_COPY = 20_000_000


@dataclass
class File:
    path: Path
    kind: str  # text, convert, secret, binary
    copy: Path | None = None
    note: str = ""  # why its contents were not read
    cloud: bool = False  # opening it would download it

    @property
    def name(self):
        return self.path.name

    @property
    def best(self):
        """The version an agent should open."""
        return self.path if self.note or not self.copy else self.copy


@dataclass
class Folder:
    path: Path
    rel: str  # "" for the top folder, otherwise "a/b"
    depth: int
    readme: Path  # where this folder's README goes, or its index.md in a context folder
    files: list = field(default_factory=list)
    folders: list = field(default_factory=list)
    own: str = ""  # what a person wrote in this folder's README
    leftovers: list = field(default_factory=list)

    @property
    def name(self):
        return self.path.name


def scan(layout, download=False):
    """The folder tree, without empty folders. Links are never followed.

    Copies and READMEs from an earlier run whose files are gone are listed as the top folder's leftovers."""
    top = _scan(layout, layout.root, "", 0, _patterns(layout.root), download)
    if layout.mirror and layout.out.is_dir():
        expected = {p for f in walk(top) for p in [f.readme, *(x.copy for x in f.files if x.copy)]}
        top.leftovers = [p for p in sorted(layout.out.rglob("*.md")) if p not in expected and _ours(p)]
    return top


def find(layout, path):
    """The entry for one file, or None if the tool skips it."""
    try:
        parts = path.relative_to(layout.root).parts
    except ValueError:
        return None
    patterns, at = _patterns(layout.root), layout.root
    for n, part in enumerate(parts):
        entry = next((e for e in _entries(at, "/".join(parts[:n]), patterns) if e.name == part), None)
        if entry is None or entry.is_dir(follow_symlinks=False) != (n < len(parts) - 1):
            return None
        if n == len(parts) - 1:
            return next((f for f in siblings(layout, at) if f.name == part), None)
        at = at / part
    return None


def siblings(layout, folder):
    """The entries for the files in one folder."""
    rel = "" if folder == layout.root else folder.relative_to(layout.root).as_posix()
    return _scan(layout, folder, rel, 0, _patterns(layout.root), False, deep=False).files


def _patterns(root):
    ignore = root / IGNORE_FILE
    if not ignore.is_file():
        return []
    lines = (line.strip() for line in ignore.read_text(encoding="utf-8").splitlines())
    return [line.rstrip("/") for line in lines if line and not line.startswith("#")]


def _entries(path, rel, patterns):
    entries = sorted(os.scandir(path), key=lambda e: (e.name.lower(), e.name))
    entries = [e for e in entries if not _skipped(e, rel, patterns)]
    ignored = _git_ignored(path, [e.name for e in entries])
    return [e for e in entries if e.name not in ignored]


def _scan(layout, path, rel, depth, patterns, download, deep=True):
    out = layout.out / rel
    folder = Folder(path, rel, depth, out / layout.start.name)
    person, used = None, set(okf.RESERVED)
    for entry in _entries(path, rel, patterns):
        child = Path(entry.path)
        if entry.is_dir(follow_symlinks=False):
            if not deep:
                continue
            below = _scan(layout, child, f"{rel}/{entry.name}".lstrip("/"), depth + 1, patterns, download)
            folder.leftovers += below.leftovers
            if below.files or below.folders or below.own.strip():
                folder.folders.append(below)
            elif not layout.mirror and below.readme.is_file() and _ours(below.readme):
                folder.leftovers.append(below.readme)
        elif not entry.is_file(follow_symlinks=False):
            continue
        elif entry.name.lower() == "readme.md" and person is None and not layout.mirror:
            person = folder.readme = child
            folder.own = readme.own_text(files.read(child))
        elif not _cloud_only(entry) and convert.is_copy(child):
            if not layout.mirror and not child.with_suffix("").exists():
                folder.leftovers.append(child)
        else:
            folder.files.append(_file(entry, child, out, used, layout.mirror, download))
    return folder


def _file(entry, path, out, used, mirror, download):
    suffix = path.suffix.lower()
    cloud = _cloud_only(entry) and not download
    copied = suffix in convert.SUFFIXES or (mirror and suffix in convert.TEXT)
    if any(fnmatch.fnmatch(path.name.lower(), p) for p in SECRET_FILES):
        kind = "secret"
    elif suffix in convert.SUFFIXES:
        kind = "convert"
    elif cloud:
        kind = "text" if copied else "binary"  # looking inside would download it
    else:
        kind = _sniff(path)
    note = NOTES.get(kind, "")
    if cloud and kind == "binary":
        note = CLOUD_NOTE
    copy = None
    if copied and not note and (kind == "convert" or entry.stat().st_size <= MAX_TEXT_COPY):
        name = path.name if mirror and suffix == ".md" else path.name + ".md"
        while mirror and name.lower() in used:
            name += ".md"
        used.add(name.lower())
        copy = out / name
    return File(path, kind, copy, note, cloud)


def _cloud_only(entry):
    """True for a placeholder that OneDrive, SharePoint, iCloud or Dropbox fills in only when it is opened."""
    info = entry.stat(follow_symlinks=False)
    return bool(getattr(info, "st_flags", 0) & 0x40000000  # macOS SF_DATALESS
                or getattr(info, "st_file_attributes", 0) & 0x441000)  # Windows OFFLINE and RECALL_ON_*


def _ours(path):
    if path.is_symlink():
        return False
    return convert.is_copy(path) or (path.name.lower() in ("readme.md", "index.md") and readme.is_ours(files.read(path)))


def _skipped(entry, rel, patterns):
    name = entry.name
    if name.startswith((".", "~$")) or entry.is_symlink():
        return True
    if entry.is_dir(follow_symlinks=False):
        if name.lower() in SKIP_DIRS:
            return True
    elif name.lower() in SKIP_FILES:
        return True
    where = f"{rel}/{name}".lstrip("/")
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(where, p) for p in patterns)


def _git_ignored(path, names):
    if not names:
        return set()
    try:
        # fsmonitor is off because a repository's own config could name a program to run there.
        run = subprocess.run(["git", "-c", "core.fsmonitor=false", "check-ignore", "-z", "--stdin"], cwd=path,
                             input="\0".join(names).encode("utf-8", "surrogateescape"), capture_output=True)
    except FileNotFoundError:
        return set()
    return set(run.stdout.decode("utf-8", "surrogateescape").split("\0"))


def _sniff(path):
    try:
        with open(path, "rb") as f:
            start = f.read(8192)
    except OSError:
        return "binary"
    if start.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "text"
    return "binary" if b"\0" in start else "text"


def walk(folder):
    """Every folder in the tree, this one first."""
    yield folder
    for below in folder.folders:
        yield from walk(below)
