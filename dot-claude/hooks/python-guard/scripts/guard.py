#!/usr/bin/env python3
"""Claude Code hook: Python code that breaks a rule is not written, and work that breaks one is not finished.

  PreToolUse  Write|Edit|NotebookEdit   checks the file as it would look after the edit
  PreToolUse  Bash                      checks package installs
  SessionStart                          records what was there before
  Stop, SubagentStop                    checks everything changed since, however it was changed

Exit code 2 blocks and sends stderr to the agent. Everything here is local text comparison;
the only network call asks PyPI about a package being added."""
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import packages  # noqa: E402
import scan  # noqa: E402

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
MAX_BASELINE = 300
MAX_REPEATS = 3


def deny(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def ask(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}}))
    sys.exit(0)


def read(path):
    try:
        return pathlib.Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError, IsADirectoryError):
        return ""


# ---- before an edit

def after_edit(tool, args, before):
    """The file as it would be after this call, or None when the tool will refuse the call itself."""
    if tool == "Write":
        return args.get("content", "")
    old, new = args.get("old_string", ""), args.get("new_string", "")
    if not old:
        return new if not before else None
    if old not in before:
        return None
    return before.replace(old, new) if args.get("replace_all") else before.replace(old, new, 1)


def protect(path, before, after):
    posix = pathlib.Path(os.path.realpath(path)).as_posix()
    if posix.endswith("/" + scan.POLICY) or pathlib.Path(posix).is_relative_to(scan.PLUGIN):
        deny("python-guard: the checks and their exceptions can only be changed by a person. Fix the code instead.")
    if re.search(r"/\.claude/settings[\w.]*\.json$", posix):
        if after is None or after.count("python-guard") < before.count("python-guard") or "disableAllHooks" in after and "disableAllHooks" not in before:
            deny("python-guard: this edit would switch the secure-coding hooks off. A person has to make it.")


def before_edit(event, root):
    tool, args = event["tool_name"], event["tool_input"]
    path = os.path.join(event.get("cwd") or root, args.get("file_path") or args.get("notebook_path") or "")
    before = read(path)
    if tool == "NotebookEdit":
        protect(path, before, before)
        if args.get("cell_type") == "markdown" or args.get("edit_mode") == "delete":
            return
        after, before = scan.without_magics(args.get("new_source", "")), ""
    else:
        after = after_edit(tool, args, before)
        protect(path, before, after)
    name = scan.relative(path, root)
    if after is None or name is None or scan.excluded(name):
        return
    if scan.is_python(name):
        if tool == "NotebookEdit":
            name = re.sub(r"\.ipynb$", ".py", name)
        findings = scan.scan(after, name)
        if findings:
            findings = scan.new_only(findings, scan.fingerprints(scan.scan(before, name)))
        if findings:
            deny(f"python-guard: {name} was not changed. Fix these and send the edit again.\n" + scan.report(name, findings))
    elif packages.is_manifest(name):
        problems = manifest_problems(name, before, after)
        if problems:
            deny(f"python-guard: {name} was not changed.\n" + "\n".join("- " + p for p in problems))


def manifest_problems(name, before, after):
    old_packages, old_problems = packages.manifest_entries(name, before)
    new_packages, new_problems = packages.manifest_entries(name, after)
    return [p for p in new_problems if p not in old_problems] + packages.check_packages(set(new_packages) - set(old_packages))


def before_command(event):
    command = event["tool_input"].get("command", "")
    if re.search(r"\.claude/(?:python-guard|settings)|python-guard/(?:scripts|hooks|config)", command) and re.search(
            r"(?:^|[\s;&|])(?:rm|mv|cp|tee|sed\s+-\w*i|truncate|chmod|ln|unlink|dd|install)\b|>|\bgit\s+(?:checkout|restore|rm|stash)\b|write_text|open\(", command):
        deny("python-guard: the checks can only be changed by a person. Fix the code instead.")
    problems, wanted = packages.check_command(command)
    problems += packages.check_packages(wanted)
    if problems:
        deny("python-guard: command not run.\n" + "\n".join("- " + p for p in problems))


# ---- before finishing

def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True, timeout=60)


def git_lines(root, *args):
    done = git(root, *args)
    return [n for n in done.stdout.decode("utf-8", "replace").split("\0") if n] if done.returncode == 0 else []


def state_file(event):
    folder = pathlib.Path(os.environ.get("CLAUDE_PLUGIN_DATA") or pathlib.Path(tempfile.gettempdir()) / "python-guard") / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (re.sub(r"\W", "_", event.get("session_id") or "none") + ".json")


def candidates(root, base):
    """Files that differ from the base commit, relative to root."""
    if base:
        names = git_lines(root, "diff", "--name-only", "--relative", "--no-renames", "-z", base) + git_lines(root, "ls-files", "-o", "--exclude-standard", "-z")
    else:
        names = []
        for folder, folders, files in os.walk(root):
            folders[:] = [d for d in folders if not d.startswith(".") and d not in {"node_modules", "venv", "site-packages", "__pycache__"}]
            names += [scan.relative(os.path.join(folder, f), root) for f in files]
    return sorted({n for n in names if n and (scan.is_python(n) or packages.is_manifest(n)) and not scan.excluded(n) and os.path.isfile(os.path.join(root, n))})


def base_commit(root):
    if git(root, "rev-parse", "--git-dir").returncode:
        return None
    head = git(root, "rev-parse", "--verify", "-q", "HEAD")
    return head.stdout.decode().strip() if head.returncode == 0 else EMPTY_TREE


def load_state(event):
    try:
        return json.loads(read(state_file(event)))
    except ValueError:
        return None


def session_start(event, root):
    path = state_file(event)
    try:
        scan.ruff_command()
    except scan.CannotCheck as e:
        print(json.dumps({"systemMessage": f"python-guard: no Python can be written until this is fixed. {e}"}))
        return
    if path.exists():  # resumed or compacted: keep the first record
        return
    base = base_commit(root)
    earlier = {}
    for name in candidates(root, base)[:MAX_BASELINE]:
        content = read(os.path.join(root, name))
        earlier[name] = content if packages.is_manifest(name) else scan.fingerprints(scan.scan(content, name, finish=True))
    path.write_text(json.dumps({"policy": scan.read_policy(root), "base": base, "earlier": earlier, "at": datetime.datetime.now().timestamp()}), encoding="utf-8")


def before_finish(event, root):
    state = load_state(event) or {"base": base_commit(root), "earlier": {}, "at": 0}
    blocks, count = [], 0
    for name in candidates(root, state["base"]):
        full = os.path.join(root, name)
        earlier = state["earlier"].get(name)
        if not state["base"] and os.path.getmtime(full) < state["at"]:
            continue
        content = read(full)

        def committed():
            shown = git(root, "show", f"{state['base']}:./{name}") if state["base"] else None
            return shown.stdout.decode("utf-8", "replace") if shown and shown.returncode == 0 else ""

        if packages.is_manifest(name):
            try:
                problems = manifest_problems(name, committed() if earlier is None else earlier, content)
            except scan.CannotCheck:
                continue  # offline: the install command itself was already held for a person
            if problems:
                blocks.append(f"{name}\n" + "\n".join("- " + p for p in problems))
                count += len(problems)
            continue
        findings = scan.scan(content, name, finish=True)
        if findings:
            if earlier is None:
                earlier = scan.fingerprints(scan.scan(committed(), name, finish=True))
            findings = scan.new_only(findings, earlier)
        if findings:
            blocks.append(scan.report(name, findings))
            count += len(findings)
    text = "\n".join(blocks[:10])
    repeats = state.get("repeats", 0) + 1 if text and text == state.get("last") else 1
    state.update(last=text, repeats=repeats)
    state_file(event).write_text(json.dumps(state), encoding="utf-8")
    if blocks and repeats > MAX_REPEATS:
        print(json.dumps({"systemMessage": f"python-guard: still unfixed after {MAX_REPEATS} tries. A person needs to look.\n{text}"}))
    elif blocks:
        deny(f"python-guard: {count} problem(s) in the code changed this session. Fix them all in one pass before finishing.\n{text}")


def main():
    event = json.load(sys.stdin)
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    kind = event["hook_event_name"]
    # The policy is read as it stood when the session began, so changing it during one has no effect.
    scan.CONFIG.update((load_state(event) or {}).get("policy", scan.read_policy(root)))
    try:
        if kind == "PreToolUse" and event["tool_name"] == "Bash":
            before_command(event)
        elif kind == "PreToolUse":
            before_edit(event, root)
        elif kind == "SessionStart":
            session_start(event, root)
        elif kind in ("Stop", "SubagentStop"):
            before_finish(event, root)
    except scan.CannotCheck as e:
        if kind == "PreToolUse" and "PyPI" in str(e):
            ask(f"python-guard could not check a package. {e}")
        if kind == "PreToolUse":
            deny(f"python-guard cannot run, so nothing was written. {e}")
        print(f"python-guard could not check this session. {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:  # a bug in the hook must not wave code through
        print(f"python-guard failed: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2 if kind == "PreToolUse" else 1)


if __name__ == "__main__":
    main()
