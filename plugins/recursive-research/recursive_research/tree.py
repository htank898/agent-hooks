"""Find the folders and files to document, and decide how each file can be read."""
import fnmatch
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import convert, files, readme

STATE_DIR = ".recursive-research"
IGNORE_FILE = ".recursive-researchignore"
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "site-packages", "target", "dist", "build",
             "vendor", "bower_components"}
SKIP_FILES = {"thumbs.db", "desktop.ini"}
SECRET_FILES = ["*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk", "*.env",
                "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "credentials*", "secrets*", "secret.*",
                "client_secret*", "service-account*.json", "service_account*.json", "passwords*"]

NOTES = {"secret": "Looks like it holds secrets, so it was not read.", "binary": "Not a text file. Not read."}


@dataclass
class File:
    path: Path
    kind: str  # text, convert, secret, binary
    copy: Path | None = None
    note: str = ""  # why its contents were not read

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
    files: list = field(default_factory=list)
    folders: list = field(default_factory=list)
    readme: Path | None = None
    own: str = ""  # what a person wrote in that README
    leftovers: list = field(default_factory=list)

    @property
    def name(self):
        return self.path.name


def scan(root):
    """The folder tree under root, without empty folders. Links are never followed.

    Copies and READMEs from an earlier run whose files are gone are listed as the top folder's leftovers."""
    patterns = []
    ignore = root / IGNORE_FILE
    if ignore.is_file():
        lines = (line.strip() for line in ignore.read_text(encoding="utf-8").splitlines())
        patterns = [line.rstrip("/") for line in lines if line and not line.startswith("#")]
    return _scan(root, "", 0, patterns)


def _scan(path, rel, depth, patterns):
    folder = Folder(path, rel, depth)
    entries = sorted(os.scandir(path), key=lambda e: (e.name.lower(), e.name))
    entries = [e for e in entries if not _skipped(e, rel, patterns)]
    ignored = _git_ignored(path, [e.name for e in entries])
    for entry in entries:
        if entry.name in ignored:
            continue
        child = Path(entry.path)
        if entry.is_dir(follow_symlinks=False):
            below = _scan(child, f"{rel}/{entry.name}".lstrip("/"), depth + 1, patterns)
            folder.leftovers += below.leftovers
            if below.files or below.folders or below.own.strip():
                folder.folders.append(below)
            elif below.readme:
                folder.leftovers.append(below.readme)
        elif not entry.is_file(follow_symlinks=False):
            continue
        elif entry.name.lower() == "readme.md" and folder.readme is None:
            folder.readme = child
            folder.own = readme.own_text(files.read(child))
        elif convert.is_copy(child):
            if not child.with_suffix("").exists():
                folder.leftovers.append(child)
        else:
            kind = _kind(child)
            copy = child.with_name(child.name + ".md") if kind == "convert" else None
            folder.files.append(File(child, kind, copy, NOTES.get(kind, "")))
    return folder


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


def _kind(path):
    name = path.name.lower()
    if any(fnmatch.fnmatch(name, p) for p in SECRET_FILES):
        return "secret"
    if path.suffix.lower() in convert.SUFFIXES:
        return "convert"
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
