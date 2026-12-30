"""Write a context folder as an Open Knowledge Format bundle: frontmatter on every copy, and an index.md per folder.

The format: https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md"""
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import quote

from . import VERSION, convert, files

SPEC_VERSION = "0.3"
WRITTEN = "<!-- Written by open-knowledge, and replaced on the next run. -->"
WRITTEN_BEFORE = "<!-- Written by dot-context, and replaced on the next run. -->"
# In the context folder, if the recursive-research plugin wrote them. Claude's words, which this tool only passes on.
DESCRIBED = "recursive-research"
GUIDE, GLOSSARY, NOTES = "README.md", "glossary.md", ".descriptions.json"
MAX_SAME = 20
MAX_NAMES = 6
RESERVED = {"index.md", "log.md"}
OURS = {"okf_version", "title"}
TYPES = {".doc": "Word Document", ".docx": "Word Document", ".docm": "Word Document", ".rtf": "Text Document",
         ".odt": "Text Document", ".ppt": "PowerPoint Presentation", ".pptx": "PowerPoint Presentation",
         ".pptm": "PowerPoint Presentation", ".odp": "Presentation", ".xls": "Excel Workbook",
         ".xlsx": "Excel Workbook", ".xlsm": "Excel Workbook", ".ods": "Spreadsheet", ".pdf": "PDF Document",
         ".msg": "Email", ".epub": "Book", ".csv": "CSV Table", ".tsv": "TSV Table", ".md": "Markdown Document",
         ".markdown": "Markdown Document", ".html": "Web Page", ".htm": "Web Page"}


class Notes:
    """What recursive-research says about the files, folders and topics. Empty without that plugin."""

    def __init__(self, out):
        self.place = out / DESCRIBED
        path = self.place / NOTES
        found = json.loads(files.read(path)) if path.is_file() and not path.is_symlink() else {}
        self.found = found if found.get("version") == 1 else {}

    def file(self, file, root):
        """What it says about one file, unless the file changed since."""
        said = self.found.get("files", {}).get(file.path.relative_to(root).as_posix())
        info = file.path.stat()
        return said if said and said["stamp"] == [info.st_size, info.st_mtime_ns] else {}

    def folder(self, folder):
        return self.found.get("folders", {}).get(folder.rel)

    def pages(self):
        """Name, page and description of each page that leads to files by what they are about."""
        rows = [(t["title"], self.place / t["path"], f"{t['description']} ({t['files']} files)") for t in self.found.get("topics", [])]
        rows.append(("Glossary", self.place / GLOSSARY, "Terms, names and abbreviations, and where each is explained."))
        rows.append(("Guide to every folder", self.place / GUIDE, "What each folder holds and where to look, written by Claude."))
        return [row for row in rows if row[1].is_file()]


def concept(file, said):
    """The copy's text with its frontmatter brought up to date.

    The two times are kept for as long as the contents are the same, so a run that changes nothing writes nothing."""
    front, rest = convert.split(files.read(file.copy))
    made = re.search(r"^generated: .*$", front, re.MULTILINE)
    changed = re.search(r'^    last_modified: "([^"]+)"$', front, re.MULTILINE)
    lines = [f"type: {TYPES.get(file.path.suffix.lower(), 'Text Document')}", f"title: {_quoted(file.name)}",
             f"description: {_quoted(said.get('description') or convert.opening(file.copy))}",
             *([f"tags: {json.dumps(said['tags'], ensure_ascii=False)}"] if said.get("tags") else []), "sources:", "  - id: original", f"    resource: {_quoted(href(file.path, file.copy.parent))}",
              f"    title: {_quoted(file.name)}",
              f'    last_modified: "{changed[1] if changed else _time(file.path.stat().st_mtime)}"',
              made[0] if made else f'generated: {{ by: "{_actor()}", at: "{_time()}" }}']
    return _front(lines) + rest


def is_ours(text):
    return WRITTEN in text or WRITTEN_BEFORE in text


def index(folder, source, notes, root):
    """The page for one folder. The format allows only headings with entries under them."""
    def entry(name, target, text):
        return f"* [{_label(name)}]({href(target, folder.index.parent)}) - {text}"

    out = []
    if source:
        out += ["# About this folder", "", f"* [{_label(folder.name)}](./) - Markdown copies, for reading only. The "
                f"originals are in `{source}`, in the same layout. Make changes there."]
        out.append("")
        if pages := notes.pages():
            out += ["# Find by topic", "", *(entry(name, page, _plain(text)) for name, page, text in pages), ""]
    if folder.files:
        out += ["# Files here", ""]
        # One line for a kind of unreadable file that a folder holds many of, such as photos.
        counts = Counter(_kind(f) for f in folder.files if f.kind == "binary")
        many = {kind: n for kind, n in sorted(counts.items()) if n > MAX_SAME}
        for file in folder.files:
            if file.kind != "binary" or _kind(file) not in many:
                said = notes.file(file, root).get("description")
                text = file.note or _plain(said or (convert.opening(file.copy) if file.copy else "Not copied."))
                out.append(entry(file.best.name, file.best, f"{text} ({size(file.best)})"))
        out += [entry(f"{n} {kind} files", folder.path, "Not text files. Not read.") for kind, n in many.items()]
        out.append("")
    if folder.folders:
        out += ["# Folders beneath", ""]
        out += [entry(f"{f.name}/", f.index, _plain(notes.folder(f) or _holds(f))) for f in folder.folders] + [""]
    return "\n".join([*out, WRITTEN, ""])


def _kind(file):
    return file.path.suffix.lower() or "(no extension)"


def _holds(folder):
    names = [f"{f.name}/" for f in folder.folders] + [f.name for f in folder.files]
    more = f" and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else ""
    return ", ".join(names[:MAX_NAMES]) + more


def bundle(folder):
    """The top index.md says what the bundle is. Keys that people added there, such as a license, are kept."""
    lines = [f'okf_version: "{SPEC_VERSION}"', f"title: {_quoted(folder.name)}"]
    if folder.index.is_file():
        old = re.match(r"---\r?\n(.*?\n)---\r?\n", files.read(folder.index), re.DOTALL)
        ours = False
        for line in old[1].splitlines() if old else []:
            if line[:1] not in ("", " ", "\t", "-", "#"):
                ours = line.split(":")[0].strip("\"' ") in OURS
            if not ours:
                lines.append(line)
    return _front(lines)


def href(target, start):
    try:
        return quote(os.path.relpath(target, start).replace(os.sep, "/"))
    except ValueError:  # Windows, on another drive
        return target.as_uri()


def _label(name):
    return re.sub(r"([\[\]\\`<])", r"\\\1", name)


def _plain(text):
    """One line that cannot open a comment or a tag of its own."""
    return " ".join(text.split()).replace("<", "&lt;")


def size(path):
    size = path.stat().st_size
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _front(lines):
    return "---\n" + "\n".join(lines) + "\n---\n"


def _quoted(text):
    """A JSON string, which YAML reads the same way."""
    return json.dumps(" ".join("".join(c if c.isprintable() else " " for c in text).split()), ensure_ascii=False)


def _time(stamp=None):
    now = datetime.now(timezone.utc) if stamp is None else datetime.fromtimestamp(stamp, timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _actor():
    return f"open-knowledge/{VERSION}"
