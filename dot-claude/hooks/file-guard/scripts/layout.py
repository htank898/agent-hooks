"""A folder layout: reading the settings, and telling whether a path fits.

A layout is a tree of nodes. In each node:
  folders    name -> node for the folders allowed directly inside; left out, anything goes from here down
  files      names of the files allowed directly inside; left out, any file is fine
  readonly   files from here down may be added but not changed
  unique     a named group that no two entries of this folder may share
  about, label, files_label    wording for people and agents
A name is a glob such as *.md, or a regular expression when it starts with ^. An expression can use
what a folder above it captured, as {group}."""
import copy
import difflib
import fnmatch
import json
import os
import pathlib
import re
import subprocess
import unicodedata

SETTINGS = ".claude/file-guard.json"
LAYOUTS = pathlib.Path(__file__).resolve().parent.parent / "layouts"
ALWAYS = ["README.md", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "LICENSE*", "Thumbs.db", "desktop.ini"]
KNOWN = {"layout", "root", "rename", "also", "ignore"}
NODE_KEYS = {"folders", "files", "readonly", "unique", "about", "label", "files_label", "title", "source", "note"}


class BadSettings(Exception):
    pass


def names():
    return sorted(p.stem for p in LAYOUTS.glob("*.json"))


def load(project):
    """The project's Layout, or None when it has not chosen one."""
    try:
        text = (pathlib.Path(project) / SETTINGS).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        settings = json.loads(text)
    except ValueError as e:
        raise BadSettings(f"{SETTINGS} is not valid JSON: {e}") from None
    if not isinstance(settings, dict) or "layout" not in settings:
        raise BadSettings(f'{SETTINGS} needs a "layout": one of {", ".join(names())}, or a layout of your own')
    if unknown := set(settings) - KNOWN:
        raise BadSettings(f"{SETTINGS} has unknown settings: {', '.join(sorted(unknown))}")
    return Layout(project, settings, text)


def normal(name):
    return unicodedata.normalize("NFC", name)


def match(pattern, name, captured):
    """The groups captured (possibly none) when name fits, else None."""
    if not pattern.startswith("^"):
        return {} if fnmatch.fnmatchcase(name, normal(pattern)) else None
    for group, value in captured.items():
        pattern = pattern.replace("{" + group + "}", re.escape(value))
    found = re.search(pattern, name)
    return found.groupdict() if found else None


def matches_any(patterns, name):
    return any(match(p, name, {}) is not None for p in patterns)


class Layout:
    def __init__(self, project, settings, text=""):
        self.text = text
        self.root = pathlib.Path(os.path.realpath(pathlib.Path(project) / os.path.expanduser(settings.get("root", "."))))
        self.ignore = settings.get("ignore", [])
        chosen = settings["layout"]
        if isinstance(chosen, str):
            if chosen not in names():
                raise BadSettings(f'{SETTINGS}: there is no layout called "{chosen}". Choose one of {", ".join(names())}, or write your own')
            chosen = json.loads((LAYOUTS / f"{chosen}.json").read_text(encoding="utf-8"))
        self.tree = copy.deepcopy(chosen)
        self.title = self.tree.get("title", "custom layout") if isinstance(self.tree, dict) else ""
        self.verify(self.tree, "layout")
        for old, new in settings.get("rename", {}).items():
            if not self.rename(self.tree, old, new):
                raise BadSettings(f'{SETTINGS}: "rename" mentions {old}, which is not a folder in this layout')
        for name in settings.get("also", []):
            if "folders" in self.tree:
                self.tree["folders"].setdefault(name.rstrip("/"), {})
            if "files" in self.tree and not name.endswith("/"):
                self.tree["files"].append(name)

    def verify(self, node, where):
        if not isinstance(node, dict) or set(node) - NODE_KEYS:
            raise BadSettings(f"{SETTINGS}: {where} may only hold {', '.join(sorted(NODE_KEYS))}")
        if not isinstance(node.get("files", []), list) or not isinstance(node.get("folders", {}), dict):
            raise BadSettings(f'{SETTINGS}: in {where}, "files" is a list and "folders" an object')
        for pattern in [*node.get("files", []), *node.get("folders", {})]:
            try:
                re.compile(re.sub(r"\{[a-z_]+\}", "x", pattern) if pattern.startswith("^") else "")
            except re.error as e:
                raise BadSettings(f"{SETTINGS}: {pattern} in {where} is not a valid expression: {e}") from None
        for name, child in node.get("folders", {}).items():
            self.verify(child, f"{where} > {name}")

    def rename(self, node, old, new):
        folders = node.get("folders", {})
        done = old in folders
        if done:  # rebuilt, to keep the order people read it in
            node["folders"] = folders = {new if k == old else k: v for k, v in folders.items()}
        return any([self.rename(child, old, new) for child in folders.values()]) or done

    # ---- judging

    def relative(self, path):
        """Path parts below the root, or None for a path outside it."""
        path = pathlib.Path(path)
        real = pathlib.Path(os.path.realpath(path.parent)) / path.name
        try:
            return [normal(p) for p in real.relative_to(self.root).parts]
        except ValueError:
            return None

    def exempt(self, parts):
        return parts[-1].startswith(".") or any(fnmatch.fnmatchcase("/".join(parts), p.rstrip("/")) or fnmatch.fnmatchcase(parts[-1], p.rstrip("/")) for p in self.ignore)

    def enter(self, node, captured, name):
        """The node and captures for a folder called name, or None when it is not allowed."""
        for pattern, child in node["folders"].items():
            groups = match(pattern, name, captured)
            if groups is not None:
                return child, {**captured, **groups}
        return None

    def file_groups(self, node, captured, name):
        if "files" not in node or matches_any(ALWAYS, name):
            return {}
        return next((g for g in (match(p, name, captured) for p in node["files"]) if g is not None), None)

    def key(self, node, captured, name, is_dir):
        """What this entry must not share with another one in the same folder."""
        if "unique" not in node:
            return None
        found = self.enter(node, captured, name) if is_dir else None
        groups = found[1] if found else (self.file_groups(node, captured, name) or {}) if not is_dir else {}
        return groups.get(node["unique"])

    def check(self, path):
        """(where, what is wrong) for one file, whether or not it exists yet, else None."""
        parts = self.relative(path)
        if not parts:
            return None
        node, captured = self.tree, {}
        for i, name in enumerate(parts):
            here, is_dir = parts[:i], i < len(parts) - 1
            if self.exempt(parts[:i + 1]):
                return None
            if is_dir and "folders" not in node:
                return None
            fits = self.enter(node, captured, name) if is_dir else self.file_groups(node, captured, name)
            if fits is None:
                return self.not_ignored([self.misplaced(node, here, name, is_dir)])
            key = self.key(node, captured, name, is_dir)
            if key:
                twins = [n for n, d in self.entries(here) if n != name and self.key(node, captured, n, d) == key]
                if twins:
                    return self.duplicate(here, key, [*twins, name])
            if is_dir:
                node, captured = fits
        return None

    def scan(self):
        """Every problem in the workspace now, as {where: what is wrong}."""
        found, stack = [], [([], self.tree, {})]
        while stack:
            here, node, captured = stack.pop()
            keys = {}
            for name, is_dir in self.entries(here):
                if self.exempt([*here, name]):
                    continue
                if is_dir and "folders" not in node:
                    continue
                fits = self.enter(node, captured, name) if is_dir else self.file_groups(node, captured, name)
                if fits is None:
                    found.append(self.misplaced(node, here, name, is_dir))
                    continue
                keys.setdefault(self.key(node, captured, name, is_dir), []).append(name)
                if is_dir and not self.path([*here, name]).is_symlink():
                    stack.append(([*here, name], *fits))
            found += [self.duplicate(here, key, twins) for key, twins in keys.items() if key and len(twins) > 1]
        ignored = self.git_ignored([where for where, _ in found])
        return dict(sorted((where, what) for where, what in found if where not in ignored))

    def path(self, parts):
        return self.root.joinpath(*parts)

    def entries(self, here):
        try:
            with os.scandir(self.path(here)) as it:
                return sorted((normal(e.name), e.is_dir()) for e in it)
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            return []

    def not_ignored(self, problems):
        return None if self.git_ignored([problems[0][0]]) else problems[0]

    def git_ignored(self, wheres):
        """Build output, dependencies and the like are git's business, not the layout's."""
        if not wheres:
            return set()
        try:
            done = subprocess.run(["git", "-C", str(self.root), "check-ignore", "-z", "--stdin"], input="\0".join(wheres).encode(), capture_output=True, timeout=30)
        except FileNotFoundError:
            return set()
        return {normal(n) for n in done.stdout.decode("utf-8", "replace").split("\0") if n}

    def readonly_files(self):
        """{file: [size, modified]} for everything that may be added to but not changed."""
        found, stack = {}, [([], self.tree, {}, False)]
        while stack:
            here, node, captured, locked = stack.pop()
            locked = locked or node.get("readonly", False)
            if not locked and "folders" not in node:
                continue
            for name, is_dir in self.entries(here):
                parts = [*here, name]
                if self.exempt(parts):
                    continue
                if not is_dir:
                    if locked and not matches_any(ALWAYS, name):
                        stat = self.path(parts).lstat()
                        found["/".join(parts)] = [stat.st_size, stat.st_mtime_ns]
                elif not self.path(parts).is_symlink():
                    fits = self.enter(node, captured, name) if "folders" in node else ({}, captured)
                    if fits or locked:
                        stack.append((parts, *(fits or ({}, captured)), locked))
        return found

    # ---- wording

    def misplaced(self, node, here, name, is_dir):
        where = "/".join([*here, name]) + ("/" if is_dir else "")
        place = "/".join(here) + "/" if here else "the top level"
        if is_dir:
            options = [self.describe(k, v) for k, v in node["folders"].items()]
            text = f"{where} is not in the layout. " + (f"Folders in {place} can be: {'; '.join(options)}." if options else f"{place} takes no subfolders.")
            near = {k.casefold(): k for k in node["folders"] if not k.startswith("^")}
            close = difflib.get_close_matches(name.casefold(), near, 1, 0.75)
            if close:
                text += f" Did you mean {near[close[0]]}/?"
        else:
            label = node.get("files_label") or ", ".join(node["files"])
            text = f"{where} is not in the layout. " + (f"Files in {place} are named like: {label}." if label else f"{place} takes no loose files.")
            if node.get("folders", True):
                text += " Put it in a folder: " + "; ".join(self.describe(k, v) for k, v in node.get("folders", {}).items()) + "." if node.get("folders") else " Put it in a subfolder."
        return where, text

    def duplicate(self, here, key, twins):
        return "/".join([*here, key]), f"{key} is used more than once in {'/'.join(here) or 'the top level'}: {', '.join(sorted(twins))}. Give the new one the next free number."

    @staticmethod
    def describe(name, node):
        shown = node.get("label") or ("any name" if name == "*" else name)
        return shown + (f" ({node['about']})" if "about" in node else "")

    def outline(self):
        """The layout as an agent or a person reads it."""
        lines = [f"Folder layout: {self.title}"]

        def add(node, depth):
            if "files" in node and (node["files"] or node.get("files_label")):
                lines.append("  " * depth + "files: " + (node.get("files_label") or ", ".join(node["files"])))
            for name, child in node.get("folders", {}).items():
                if name == "*" and not child.get("about"):
                    continue
                lines.append("  " * depth + (child.get("label") or name) + "/" + (f"  {child['about']}" if "about" in child else ""))
                add(child, depth + 1)

        add(self.tree, 1)
        if "note" in self.tree:
            lines.append(self.tree["note"])
        return "\n".join(lines)
