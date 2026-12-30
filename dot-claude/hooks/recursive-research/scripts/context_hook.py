#!/usr/bin/env python3
"""Keep a context folder current, and have agents read it instead of the original documents. Calls no model.

It acts only in folders that recursive-research has been run on, on this computer, with a context folder."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))

from recursive_research import convert, files, layout, okf, readme, tree

SYNC_SECONDS = 100
MAX_NAMED = 20


def main():
    event = json.load(sys.stdin)
    cwd = Path(event["cwd"])
    if event["hook_event_name"] == "SessionStart":
        return start(cwd)
    if event["hook_event_name"] == "PostToolBatch":
        return after(cwd, event["tool_calls"])
    given = event["tool_input"]
    path, where = locate(cwd, given.get("file_path") or given.get("notebook_path"))
    if not where:
        return None
    inside = where.out == path or where.out in path.parents
    tool = event["tool_name"]
    if tool in ("Write", "Edit", "NotebookEdit"):
        if inside and not is_note(where, path):
            return deny(f"{where.out} is written by recursive-research, and changes there are lost. "
                        f"Change the original in {where.root} instead. The copy follows by itself.")
        return None
    return read_copy(cwd, where, path) if inside else read_original(where, path, given)


def locate(cwd, named):
    """The full path, and the context that covers it if there is one."""
    if not named:
        return None, None
    path = (cwd / Path(named).expanduser()).resolve()
    where = layout.covering(path)
    return path, where if where and layout.is_known(where) else None


def is_note(where, path):
    """An agent's own note, unless the documents have a folder of that name too and this is a copy from it."""
    if where.out / layout.MEMORY_DIR not in path.parents:
        return False
    return not path.is_file() or not (convert.is_copy(path) or readme.is_ours(files.read(path)))


def start(cwd):
    where = layout.covering(cwd.resolve())
    if not where or not layout.is_known(where):
        return None
    done, why = attempt(where, "--sync", timeout=SYNC_SECONDS)
    answer, note = {}, "Every document that can be read was converted and brought up to date just now."
    if not done:
        note = (f"The conversion failed just now ({why}), so new files can be missing. Tell the user before you rely on "
                "it. Each document is still checked when you read its copy.")
        answer["systemMessage"] = f"recursive-research could not convert the documents in {where.root}: {why}"
    note += problems(where)
    return {**answer, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": (
        f"The documents in {where.root} have Markdown copies in {where.out}, in the same layout. {note} "
        f"Start at {where.start}, and read and search in {where.out} by its full path, because a plain "
        "search skips hidden folders. Do not convert Word, Excel, PowerPoint or PDF files yourself to read them. "
        "Make changes in the originals, never in the copies.")}}


def problems(where):
    """What is not converted, and what in the context folder is not in Open Knowledge Format."""
    state = where.state / "cache.json"
    notes = json.loads(files.read(state)).get("unreadable", {}) if state.is_file() else {}
    unread = [name for name, note in notes.items() if note != tree.CLOUD_NOTE]
    loose = [str(p.relative_to(where.out)) for p in sorted(where.out.rglob("*.md"))
             if where.out / layout.MEMORY_DIR not in p.parents and not okf.is_valid(p)]
    text = f" These could not be converted, so open the originals if you need them: {named(unread)}." if unread else ""
    if loose:
        text += (f" These files in {where.out} are not in Open Knowledge Format, and were not written by this tool: "
                 f"{named(loose)}. Do not rely on them, and tell the user.")
    return text


def named(names):
    more = f" and {len(names) - MAX_NAMED} more" if len(names) > MAX_NAMED else ""
    return ", ".join(names[:MAX_NAMED]) + more


def after(cwd, calls):
    """Read turns down Word, Excel and PowerPoint files before PreToolUse hooks run, so point to the copy afterwards."""
    copies = []
    for call in calls:
        if call["tool_name"] != "Read" or not str(call.get("tool_response")).startswith("<tool_use_error>"):
            continue
        path, where = locate(cwd, call["tool_input"].get("file_path"))
        copy = current_copy(where, path) if where else None
        if copy:
            copies.append(f"- {path}: {copy}")
    if not copies:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolBatch", "additionalContext": (
        "Do not convert these files. Each has a Markdown copy that is up to date, so read that instead:\n"
        + "\n".join(copies))}}


def current_copy(where, path):
    """The up to date copy of an Office file or PDF, or None."""
    if not path.is_file():
        return None
    file = tree.find(where, path)
    return file.copy if file and file.kind == "convert" and refresh(where, file) else None


def read_original(where, path, given):
    if given.get("pages"):
        return None  # named pages of a PDF: the agent wants to see them, not read their text
    copy = current_copy(where, path)
    if not copy:
        return None
    extra = " To see how pages of it look, read it with the pages parameter." if path.suffix.lower() == ".pdf" else ""
    return deny(f"Read the Markdown copy instead: {copy}. It is up to date.{extra}")


def read_copy(cwd, where, path):
    """Keep the copy current. Reading it needs no permission, but only in this project and for files this tool wrote."""
    if not path.is_file():
        return None
    if path.name == "index.md":
        ours = readme.is_ours(files.read(path))
    else:
        ours = convert.is_copy(path)
    if not ours:
        return None
    if where.root.is_dir() and path.name != "index.md":
        folder = where.root / path.parent.relative_to(where.out)
        file = next((f for f in tree.siblings(where, folder) if f.copy == path), None) if folder.is_dir() else None
        if not file:
            return deny(f"The original of {path.name} is gone, so this copy is out of date.")
        if not refresh(where, file):
            return deny(f"{file.path} has changed, and its copy could not be brought up to date. "
                        "Read the original, or run recursive-research to see why.")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd).resolve()
    same = project == where.root or where.root in project.parents or project in where.root.parents
    return allow() if same else None


def refresh(where, file):
    """True once the copy matches the original."""
    info, state = file.path.stat(), where.state / "cache.json"
    seen = json.loads(files.read(state)).get("seen", {}) if state.is_file() else {}
    old = seen.get(file.path.relative_to(where.root).as_posix())
    if old and old[:2] == [info.st_size, info.st_mtime_ns]:
        digest = old[2]
    else:
        digest = files.file_digest(file.path)
    current = convert.is_current(file.copy, digest) and not convert.is_edited(file.copy)
    return current or run(where, "--only", str(file.path), timeout=SYNC_SECONDS)


def run(where, *args, timeout):
    return attempt(where, *args, timeout=timeout)[0]


def attempt(where, *args, timeout):
    """Whether the command worked, and if not, why."""
    uv = shutil.which("uv") or next(
        (str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv")) if p.exists()), None)
    if not uv:
        return False, "uv is not installed"
    try:
        done = subprocess.run([uv, "run", "--locked", "--isolated", "--no-dev", "--no-editable", "--no-python-downloads",
                               "--project", str(PLUGIN), "recursive-research", str(where.root), *args],
                              capture_output=True, text=True, errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return False, f"it took longer than {timeout} seconds"
    lines = done.stderr.strip().splitlines() or ["no reason given"]
    stopped = [line for line in lines if line.startswith("Stopped: ")]
    return done.returncode == 0, (stopped or lines[-1:])[0].removeprefix("Stopped: ")[:300]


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
