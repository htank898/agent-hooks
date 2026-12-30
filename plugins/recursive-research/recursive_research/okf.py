"""Write a context folder as an Open Knowledge Format bundle: frontmatter on every copy, and an index.md per folder.

The format: https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md"""
import json
import re
from datetime import datetime, timezone
from importlib import metadata

from . import convert, files, readme

SPEC_VERSION = "0.3"
RESERVED = {"index.md", "log.md"}
OURS = {"okf_version", "title", "description"}
TYPES = {".doc": "Word Document", ".docx": "Word Document", ".docm": "Word Document", ".rtf": "Text Document",
         ".odt": "Text Document", ".ppt": "PowerPoint Presentation", ".pptx": "PowerPoint Presentation",
         ".pptm": "PowerPoint Presentation", ".odp": "Presentation", ".xls": "Excel Workbook",
         ".xlsx": "Excel Workbook", ".xlsm": "Excel Workbook", ".ods": "Spreadsheet", ".pdf": "PDF Document",
         ".msg": "Email", ".epub": "Book", ".csv": "CSV Table", ".tsv": "TSV Table", ".md": "Markdown Document",
         ".markdown": "Markdown Document", ".html": "Web Page", ".htm": "Web Page"}


def concept(file, description):
    """The copy's text with its frontmatter brought up to date.

    The two times are kept for as long as the contents are the same, so a run that changes nothing writes nothing."""
    front, rest = convert.split(files.read(file.copy))
    made = re.search(r"^generated: .*$", front, re.MULTILINE)
    changed = re.search(r'^    last_modified: "([^"]+)"$', front, re.MULTILINE)
    lines = [f"type: {TYPES.get(file.path.suffix.lower(), 'Text Document')}", f"title: {_quoted(file.name)}"]
    if description:
        lines.append(f"description: {_quoted(description)}")
    lines += ["sources:", "  - id: original", f"    resource: {_quoted(readme.href(file.path, file.copy.parent))}",
              f"    title: {_quoted(file.name)}",
              f'    last_modified: "{changed[1] if changed else _time(file.path.stat().st_mtime)}"',
              made[0] if made else f'generated: {{ by: "{_actor()}", at: "{_time()}" }}']
    return _front(lines) + rest


def index(folder, answer, notes, paths, source, behind):
    """The page for one folder. The format allows only headings with entries under them, so the summary is one too."""
    def entry(label, target, text):
        return f"* [{readme.label(label)}]({readme.href(target, folder.readme.parent)}) - {text}"

    about = [readme.plain(answer["summary"])]
    if source:
        about.append(f"These are Markdown copies, for reading only. The originals are in `{source}`, in the same "
                     "layout. Make changes there.")
    if behind:
        about.append("Something here has changed since Claude described this folder. The lists below are up to date.")
    out = ["# About this folder", "", f"* [{readme.label(readme.plain(folder.name))}](./) - {' '.join(about)}", ""]
    if answer["where"]:
        out += ["# Where to look", ""]
        out += [entry(w["path"], paths[w["path"]], readme.plain(w["need"])) for w in answer["where"]] + [""]
    if folder.files:
        out += ["# Files here", ""]
        said = {f["name"]: f["description"] for f in answer["files"]}
        listed, groups = readme.group(folder.files)
        for file in listed:
            text = file.note or readme.plain(said.get(file.name, "")) or "No description."
            out.append(entry(file.best.name, file.best, f"{text} ({readme.size(file.best)})"))
        out += [entry(f"{n} {suffix} files", folder.path, "Not text files. Not read.") for suffix, n in groups.items()]
        out.append("")
    if folder.folders:
        out += ["# Folders beneath", ""]
        out += [entry(path, paths[path], text) for _, path, text in readme.beneath(folder, notes)] + [""]
    out.append("<!-- Written by recursive-research, and replaced on the next run. -->")
    return readme.combine("", "\n".join(out))


def bundle(folder, answer, described):
    """The top index.md says what the bundle is. Keys that people added there, such as a license, are kept."""
    lines = [f'okf_version: "{SPEC_VERSION}"', f"title: {_quoted(folder.name)}"]
    if described:
        lines.append(f"description: {_quoted(answer['one_line'])}")
    if folder.readme.is_file():
        old = re.match(r"---\r?\n(.*?\n)---\r?\n", files.read(folder.readme), re.DOTALL)
        ours = False
        for line in old[1].splitlines() if old else []:
            if line[:1] not in ("", " ", "\t", "-", "#"):
                ours = line.split(":")[0].strip("\"' ") in OURS
            if not ours:
                lines.append(line)
    return _front(lines)


def is_valid(path):
    """Whether the format accepts this file: an index or log, or a page whose frontmatter says what type it is."""
    if path.name in RESERVED:
        return True
    front = re.match(r"---\r?\n(.*?)\r?\n---\r?(\n|$)", files.read(path), re.DOTALL)
    return bool(front and re.search(r"^type:[ \t]*[^\s#]", front[1], re.MULTILINE))


def _front(lines):
    return "---\n" + "\n".join(lines) + "\n---\n"


def _quoted(text):
    """A JSON string, which YAML reads the same way."""
    return json.dumps(" ".join("".join(c if c.isprintable() else " " for c in text).split()), ensure_ascii=False)


def _time(stamp=None):
    now = datetime.now(timezone.utc) if stamp is None else datetime.fromtimestamp(stamp, timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _actor():
    try:
        return f"recursive-research/{metadata.version('recursive-research')}"
    except metadata.PackageNotFoundError:
        return "recursive-research/unknown"
