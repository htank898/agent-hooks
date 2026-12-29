"""Lay out a README. The words come from Claude; every name, link and listing comes from the folder itself."""
import os
import re
from collections import Counter
from urllib.parse import quote

START = re.compile(r"(\r?\n)*<!-- recursive-research:start pad=(\d) -->")
END = "<!-- recursive-research:end -->"
MAX_FOLDERS = 150
MAX_SAME = 20


def own_text(text):
    """What a person wrote in this README: everything outside recursive-research's block, exactly as it was."""
    match = START.search(text)
    if not match:
        return text
    end = text.find(END, match.end())
    if end < 0:
        raise ValueError(f"has a recursive-research start line without its end line ({END})")
    start = text.index("<!-- recursive-research:start", match.start())
    after = text[end + len(END) + 1:]
    return text[:start if after.strip() else start - int(match[2])] + after


def is_ours(text):
    return bool(START.search(text))


def combine(own, block):
    pad = 0 if not own else 1 if own.endswith("\n") else 2
    return f"{own}{chr(10) * pad}<!-- recursive-research:start pad={pad} -->\n{block}\n{END}\n"


def render(folder, answer, notes, paths, source="", behind=False):
    """notes maps each folder beneath to its one-line description, and paths each path beneath to the file it opens."""
    def link(path, target=None):
        return f"[{_label(path)}]({_href(target or paths[path], folder.readme.parent)})"

    has_own = bool(folder.own.strip())
    out = ["## Guide to this folder" if has_own else f"# {_plain(folder.name)}", "", _plain(answer["summary"]), ""]
    if source:
        note = f"This is a Markdown copy, for reading only. The originals are in `{source}`, in the same layout."
        out += [f"{note} Make changes there.", ""]
    if behind:
        out += ["_Something here has changed since Claude described this folder. The tables below are up to date._", ""]
    if answer["where"]:
        out += ["## Where to look", ""]
        out += [f"- {_plain(w['need'])}: {link(w['path'])}" for w in answer["where"]]
        out.append("")
    if folder.files:
        out += ["## Files here", "", "| File | What is in it | Size |", "| --- | --- | --- |"]
        said = {f["name"]: f["description"] for f in answer["files"]}
        files, groups = group(folder.files)
        for file in files:
            name = link(file.best.name, file.best)
            if file.best != file.path:
                name += f" (copy of {link(file.name, file.path)})"
            text = file.note or _plain(said.get(file.name, "")) or "No description."
            out.append(f"| {_cell(name)} | {_cell(text)} | {_size(file.best)} |")
        for suffix, count in groups.items():
            out.append(f"| {count} `{suffix}` files | Not text files. Not read. | |")
        out.append("")
    if folder.folders:
        out += ["## Folders beneath", "", *_folders(folder, notes, link), ""]
    out.append("_Written by recursive-research. Anything between its two marker lines is replaced on the next run._")
    return "\n".join(out)


def group(files):
    """Split off the kinds of unreadable file that a folder holds many of, such as photos."""
    counts = Counter(f.path.suffix.lower() for f in files if f.kind == "binary")
    groups = {suffix or "(no extension)": n for suffix, n in sorted(counts.items()) if n > MAX_SAME}
    kept = [f for f in files if f.kind != "binary" or (f.path.suffix.lower() or "(no extension)") not in groups]
    return kept, groups


def _folders(folder, notes, link):
    """All folders beneath, or only as many levels as fit."""
    levels, level = [], folder.folders
    while level:
        levels.append(level)
        level = [below for f in level for below in f.folders]
    depth, total = 1, len(levels[0])
    while depth < len(levels) and total + len(levels[depth]) <= MAX_FOLDERS:
        total += len(levels[depth])
        depth += 1
    out = []

    def add(parent, prefix, level):
        for below in parent.folders:
            path = f"{prefix}{below.name}/"
            more = sum(1 for _ in _beneath(below)) if level == depth else 0
            tail = f" ({more} more folders beneath)" if more else ""
            out.append(f"{'  ' * (level - 1)}- {link(path)}: {_plain(notes[below.rel])}{tail}")
            if level < depth:
                add(below, path, level + 1)

    add(folder, "", 1)
    return out


def _beneath(folder):
    for below in folder.folders:
        yield below
        yield from _beneath(below)


def _href(target, start):
    try:
        return quote(os.path.relpath(target, start).replace(os.sep, "/"))
    except ValueError:  # Windows, on another drive
        return target.as_uri()


def _label(path):
    return re.sub(r"([\[\]\\`<])", r"\\\1", path)


def _plain(text):
    """One line that cannot open a comment, a tag or a heading of its own."""
    return " ".join(text.split()).replace("<", "&lt;")


def _cell(text):
    return text.replace("|", "\\|")


def _size(path):
    size = path.stat().st_size
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"
