#!/usr/bin/env python3
"""Keep a context folder current and structured correctly, and have agents read it instead of the originals. Calls no model.

It sets itself up in a project that holds documents. It leaves a context folder alone that came from somewhere else.
With the "only" setting, agents are kept from reading text files outside the context folder too."""
import contextlib
import glob
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))

from open_knowledge import convert, files, layout, okf, tree

SYNC_SECONDS = 100
FIRST_SECONDS = 570  # the first time, the packages are installed and every document is new
MAX_NAMED = 20
# Shell commands that show what is in the files they are given. A best effort: a script can read anything.
READERS = {"cat", "bat", "batcat", "tac", "nl", "head", "tail", "less", "more", "sed", "awk", "gawk", "cut", "sort", "uniq",
           "grep", "egrep", "fgrep", "rg", "ag", "strings", "xxd", "od", "hexdump", "pdftotext", "pandoc", "docx2txt",
           "antiword", "catdoc", "textutil", "soffice", "libreoffice", "markitdown", "unzip", "zcat", "jq", "column", "fold"}
PREFIXES = {"sudo", "command", "time", "nice", "env", "xargs", "nohup", "exec"}
SEARCHES = {"grep", "egrep", "fgrep", "rg", "ag"}


def only():
    """Whether agents may read nothing but the context folder, where a file has a copy there."""
    return json.loads(os.environ.get("CONTEXT_ENGINE_SETTINGS") or "{}").get("only") is True


def main():
    event = json.load(sys.stdin)
    cwd = Path(event["cwd"])
    if event["hook_event_name"] == "SessionStart":
        return start(cwd)
    if event["hook_event_name"] == "PostToolBatch":
        return after(cwd, event["tool_calls"])
    if event["hook_event_name"] == "Stop":
        return stop(cwd, event.get("stop_hook_active"))
    given = event["tool_input"]
    if event["tool_name"] in ("Bash", "Grep"):
        return (shell(cwd, given.get("command", "")) if event["tool_name"] == "Bash" else search(cwd, given)) if only() else None
    path, where = locate(cwd, given.get("file_path") or given.get("notebook_path"))
    if not where:
        return None
    inside = where.out == path or where.out in path.parents
    tool = event["tool_name"]
    if tool in ("Write", "Edit", "NotebookEdit"):
        if inside and not is_others(where, path):
            return deny(f"{where.out} is written by open-knowledge, and changes there are lost. "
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


def is_others(where, path):
    """Another plugin's file, unless the documents have a folder of that name too and this is a copy from it."""
    return layout.is_others(where, path) and not (path.is_file() and tree.is_ours(path))


def start(cwd):
    where = layout.covering(cwd.resolve())
    first = not where and to_set_up(cwd)
    if first:
        where = first
    if not where or not (first or layout.is_known(where)):
        return None
    done, why = attempt(where, timeout=FIRST_SECONDS if first else SYNC_SECONDS)
    where = layout.existing(where.root) or where
    answer, note = {}, "Every document that can be read was converted and brought up to date just now."
    if not done:
        note = (f"The conversion failed just now ({why}), so new files can be missing. Tell the user before you rely on "
                "it. Each document is still checked when you read its copy.")
        answer["systemMessage"] = f"open-knowledge could not convert the documents in {where.root}: {why}"
        if not where.state.is_dir():
            return answer
    elif first:
        answer["systemMessage"] = (f"open-knowledge converted the documents in {where.root} to Markdown, in {where.out}. "
                                   "To stop that here, put a line with * in a .contextignore file.")
    found = strays(where)
    accept(where, found)
    note += problems(where, found)
    return {**answer, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": (
        f"The documents in {where.root} have Markdown copies in {where.out}, in the same layout. {note} "
        f"Start at {where.start}, and read and search in {where.out} by its full path, because a plain "
        "search skips hidden folders. Do not convert Word, Excel, PowerPoint or PDF files yourself to read them. "
        "Make changes in the originals, never in the copies."
        + (" In this project you read documents and text files only there. Reading or searching the originals is refused, and "
           "points you to the copy. Code and other files without a copy are read where they are." if only() else ""))}}


def to_set_up(cwd):
    """Where the context folder goes in a project that has documents and no context folder yet, or None."""
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd).resolve()
    if root in (Path(root.anchor), Path.home()) or root in Path.home().parents:
        return None
    before = next((folder for folder in (root, *root.parents) if layout.was_made_before(folder)), None)
    if before and not layout.was_known(before):
        return None  # it came with a download
    root = before or root
    try:
        where = layout.choose(root, False)
    except layout.LayoutError:
        return None  # a .context folder from another tool
    return where if tree.has_documents(where, text=only()) else None


def problems(where, found):
    """What is not converted, and what is in the context folder that does not belong there."""
    state = where.state / "cache.json"
    notes = json.loads(files.read(state))["unreadable"] if state.is_file() else {}
    unread = [name for name, note in notes.items() if note != tree.CLOUD_NOTE]
    text = f" These could not be converted, so open the originals if you need them: {named(unread)}." if unread else ""
    if found:
        text += (f" These files in {where.out} were not written by this tool: {named(found)}. Do not rely on them, and "
                 "tell the user.")
    return text


def named(names):
    more = f" and {len(names) - MAX_NAMED} more" if len(names) > MAX_NAMED else ""
    return ", ".join(names[:MAX_NAMED]) + more


def stop(cwd, again):
    """Put the context folder in order: shell commands can change it, or its originals, without any other hook seeing it."""
    where = layout.covering(cwd.resolve())
    if not where or not layout.is_known(where) or not where.root.is_dir():
        return None
    run(where, timeout=SYNC_SECONDS)
    known = where.state / "strays.json"
    old = json.loads(files.read(known)) if known.is_file() else []
    found = strays(where)
    new = [name for name in found if name not in old]
    if not new:
        return None
    listed = "\n".join(f"- {name}" for name in new)
    if again:
        accept(where, found)  # asked once already, so leave it to the person
        return {"systemMessage": f"open-knowledge: these files do not belong in {where.out}:\n{listed}"}
    return {"decision": "block", "reason": (
        f"These files do not belong in {where.out}, which holds only an index.md per folder and the Markdown copy of "
        f"each document in {where.root}:\n{listed}\nIf you made them in this session, move them to where they belong in "
        f"{where.root}, and their copies follow by themselves. If you did not, leave them and tell the user.")}


def strays(where):
    if not where.root.is_dir():
        return []
    return [str(p.relative_to(where.out)) for p in tree.strays(where, tree.scan(where))]


def accept(where, found):
    """Only files that turn up later are held against the session."""
    files.write(where.state / "strays.json", json.dumps(found))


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
    """The up to date copy of an Office file or PDF, or None. In the "only" mode also of a text file."""
    if not path.is_file():
        return None
    file = tree.find(where, path)
    return file.copy if file and (file.kind == "convert" or only()) and file.copy and refresh(where, file) else None


def read_original(where, path, given):
    if given.get("pages"):
        return None  # named pages of a PDF: the agent wants to see them, not read their text
    copy = current_copy(where, path)
    if not copy:
        return None
    extra = " To see how pages of it look, read it with the pages parameter." if path.suffix.lower() == ".pdf" else ""
    return deny(f"Read the Markdown copy instead: {copy}. It is up to date.{extra}")


def search(cwd, given):
    """A search with the Grep tool. Outside the context folder it would show the originals."""
    path, where = locate(cwd, given.get("path") or ".")
    if where and path.is_file() and (copy := outside_copy(where, path)):
        return deny(f"Search the Markdown copy instead: {copy}. It is up to date.")
    folder = mirrored(cwd, given.get("path") or ".", [given.get("glob") or "", given.get("type") or ""])
    return deny(f"Search {folder} instead, which has a copy of every document and text file. To search code, give a type "
                'or a glob, such as "*.py".') if folder else None


def outside_copy(where, path):
    """The current copy of an original. None for what is in the context folder already."""
    return None if where.out == path or where.out in path.parents else current_copy(where, path)


def mirrored(base, name, kinds):
    """The context folder's version of a folder that someone is about to search, if the search would show originals.

    kinds are the file patterns or types it is limited to. If none of those has copies, such as for code, it may go on."""
    kinds = [k.lower() for kind in kinds for k in re.findall(r"\w+", kind.rpartition(".")[2])]
    if kinds and not any(f".{k}" in convert.SUFFIXES | convert.TEXT or k == "markdown" for k in kinds):
        return None
    path, where = locate(base, name)
    if not where or not path.is_dir() or where.out == path or where.out in path.parents:
        return None
    folder = where.out / path.relative_to(where.root)
    return folder if folder.is_dir() else None  # otherwise nothing in it was copied


def shell(cwd, command):
    """A shell command that plainly reads or searches originals. What a script reads is not seen here."""
    try:
        words = shlex.shlex(re.sub(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", "", command, flags=re.DOTALL).replace("\n", " ; "),
                            posix=True, punctuation_chars=True)
        words.commenters = ""
        words = list(words)
    except ValueError:
        return None  # not something this can take apart
    found, folders, part, base = [], [], [], cwd
    for word in [*words, ";"]:
        if not set(word) <= set("|;&()"):
            part.append(word)
            continue
        while part and (part[0] in PREFIXES or re.match(r"\w+=", part[0])):
            part = part[1:]
        if part[:1] == ["cd"] and len(part) == 2:
            base = base / Path(part[1]).expanduser()
        elif part:
            with contextlib.suppress(OSError, ValueError):  # not a path at all, such as a long pattern
                names, kinds = arguments(part)
                paths = [p for name in names for p in glob.glob(str(base / Path(name).expanduser()))
                         or [str(base / Path(name).expanduser())]]
                found += [p for p in paths if Path(p).is_file()]
                if kinds is not None:
                    folders += [f for p in (paths or [str(base)]) if (f := mirrored(base, p, kinds))]
        part = []
    if folders:
        return deny(f"Search {folders[0]} instead, which has a copy of every document and text file. To search code, limit it "
                    'to that, such as with --include="*.py" for grep or -g "*.py" for rg.')
    copies = []
    for name in list(dict.fromkeys(found))[:MAX_NAMED]:
        path, where = locate(base, name)
        if where and (copy := outside_copy(where, path)):
            copies.append(f"- {path}: {copy}")
    if not copies:
        return None
    return deny("In this project, documents and text files are read only through their Markdown copies, which are up to date. "
                "Run the command on these instead:\n" + "\n".join(copies))


def arguments(part):
    """The paths that this one command would show, and for a search of whole folders, the kinds of file it is limited to."""
    name, flags = Path(part[0]).name, [w for w in part[1:] if w.startswith("-")]
    # An edit in place shows nothing.
    if name not in READERS or (name == "sed" and any(re.match(r"-[a-zA-Z]*i|--in-place", f) for f in flags)):
        return [], None
    names, kinds, skip = [], [], ""
    for word in part[1:]:
        if skip:
            kinds += [word] if skip == "kind" else []
            skip = ""
        elif set(word) <= set("<>&"):
            skip = "target" if ">" in word else ""
        elif word in ("-g", "--glob", "-t", "--type", "--include"):
            skip = "kind"
        elif found := re.match(r"(?:--include|--glob|--type)=(.+)|-[gt](.+)", word):
            kinds += [found[1] or found[2]] if name in SEARCHES else []
        elif not word.startswith("-"):
            names.append(word)
    if name not in SEARCHES:
        return names, None
    # Without -e or -f, the first word of a search is what to look for.
    if not any(re.match(r"-[a-zA-Z]*[ef]|--regexp|--file", f) for f in flags):
        names = names[1:]
    whole = name in ("rg", "ag") or any(re.match(r"-[a-zA-Z]*[rR]|--(dereference-)?recursive", f) for f in flags)
    return names, kinds if whole else None


def read_copy(cwd, where, path):
    """Keep the copy current. Reading it needs no permission, but only in this project and for files this tool wrote."""
    if not path.is_file():
        return None
    if path.name == "index.md":
        ours = okf.is_ours(files.read(path))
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
                        "Read the original, or run open-knowledge to see why.")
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
    try:
        done = subprocess.run([sys.executable, "-B", str(PLUGIN / "scripts/context.py"), str(where.root), *args],
                              capture_output=True, text=True, errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return False, f"it took longer than {timeout} seconds"
    lines = done.stderr.strip().splitlines() or ["no reason given"]
    stopped = [line for line in lines if line.startswith("Stopped: ")]
    return done.returncode == 0, (stopped or lines[-1:])[0].removeprefix("Stopped: ")[:300]


def allow():
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "permissionDecisionReason": "Markdown copy made by open-knowledge"}}


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


if __name__ == "__main__":
    answer = main()
    if answer:
        print(json.dumps(answer))
