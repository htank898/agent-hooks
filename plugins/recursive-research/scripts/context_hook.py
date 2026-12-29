#!/usr/bin/env python3
"""Keep a context folder current, and have agents read it instead of the original documents. Calls no model.

It acts only in folders that recursive-research has been run on, on this computer, with a context folder."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))

from recursive_research import convert, files, layout, tree

SYNC_SECONDS = 100


def main():
    event = json.load(sys.stdin)
    cwd = Path(event["cwd"])
    if event["hook_event_name"] == "SessionStart":
        return start(cwd)
    given = event["tool_input"]
    named = given.get("file_path") or given.get("notebook_path") or given.get("path")
    if not named:
        return None
    path = (cwd / Path(named).expanduser()).resolve()
    where = layout.covering(path)
    if not where or not layout.is_known(where):
        return None
    inside = where.out == path or where.out in path.parents
    tool = event["tool_name"]
    if tool in ("Write", "Edit", "NotebookEdit"):
        if inside:
            return deny(f"{where.out} is written by recursive-research, and changes there are lost. "
                        f"Change the original in {where.root} instead. The copy follows by itself.")
        return None
    if tool == "Read":
        return read_copy(where, path) if inside else read_original(where, path, given)
    # Searches in a context folder outside the project would otherwise ask for permission each time.
    return allow() if inside else None


def start(cwd):
    where = layout.covering(cwd.resolve())
    if not where or not layout.is_known(where):
        return None
    done = run(where, "--sync", timeout=SYNC_SECONDS)
    note = "It was brought up to date just now." if done else (
        "It could not be fully brought up to date just now, so it may miss new files. "
        "Each document is still checked when you read its copy.")
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": (
        f"The documents in {where.root} have Markdown copies in {where.out}, in the same layout. {note} "
        f"Start at {where.out / 'README.md'}, and read and search in {where.out} by its full path, because a plain "
        "search skips hidden folders. Do not convert Word, Excel, PowerPoint or PDF files yourself to read them. "
        "Make changes in the originals, never in the copies.")}}


def read_original(where, path, given):
    if given.get("pages") or not path.is_file():
        return None  # named pages of a PDF: the agent wants to see them, not read their text
    file = tree.find(where, path)
    if not file or file.kind != "convert" or not refresh(where, file):
        return None
    extra = " To see how pages of it look, read it with the pages parameter." if path.suffix.lower() == ".pdf" else ""
    return deny(f"Read the Markdown copy instead: {file.copy}. It is up to date.{extra}")


def read_copy(where, path):
    if where.root.is_dir() and path.is_file() and convert.is_copy(path):
        folder = where.root / path.parent.relative_to(where.out)
        file = next((f for f in tree.siblings(where, folder) if f.copy == path), None) if folder.is_dir() else None
        if not file:
            return deny(f"The original of {path.name} is gone, so this copy is out of date.")
        if not refresh(where, file):
            return deny(f"{file.path} has changed, and its copy could not be brought up to date. "
                        "Read the original, or run recursive-research to see why.")
    return allow()


def refresh(where, file):
    """True once the copy matches the original."""
    info, state = file.path.stat(), where.state / "cache.json"
    seen = json.loads(files.read(state)).get("seen", {}) if state.is_file() else {}
    old = seen.get(file.path.relative_to(where.root).as_posix())
    if old and old[:2] == [info.st_size, info.st_mtime_ns]:
        digest = old[2]
    else:
        digest = files.file_digest(file.path)
    return convert.is_current(file.copy, digest) or run(where, "--only", str(file.path), timeout=SYNC_SECONDS)


def run(where, *args, timeout):
    uv = shutil.which("uv") or next(
        (str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv")) if p.exists()), None)
    if not uv:
        return False
    try:
        return subprocess.run([uv, "run", "--locked", "--isolated", "--no-dev", "--no-editable", "--no-python-downloads",
                               "--project", str(PLUGIN), "recursive-research", str(where.root), *args],
                              capture_output=True, timeout=timeout, check=False).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def allow():
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "permissionDecisionReason": "Markdown copy made by recursive-research"}}


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


if __name__ == "__main__":
    answer = main()
    if answer:
        print(json.dumps(answer))
