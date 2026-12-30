#!/usr/bin/env python3
"""Claude Code hook: new files go where the chosen folder layout says.

  SessionStart                          tells the agent the layout, and records what was already out of place
  PreToolUse  Write|Edit|NotebookEdit   refuses a new file in the wrong place, or a change to a read-only one
  PreToolUse  Bash                      asks a person before the settings are changed
  Stop, SubagentStop                    checks the whole workspace, however the files got there

Exit code 2 blocks and sends stderr to the agent. A project without .claude/file-guard.json is left alone."""
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout  # noqa: E402

MAX_REPEATS = 2
SHOWN = 20
WRITES = re.compile(r">|(?:^|[\s;&|(])(?:rm|mv|cp|tee|sed\s+-\w*i|perl|python3?|node|truncate|ln|unlink|dd|install|touch)\b|\bgit\s+(?:checkout|restore|rm|stash|clean)\b")


def deny(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def tell_person(message):
    print(json.dumps({"systemMessage": message}))


def ask(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}}))
    sys.exit(0)


def target(event, project):
    args = event["tool_input"]
    return os.path.join(event.get("cwd") or project, args.get("file_path") or args.get("notebook_path") or "")


def guard_settings(event, project):
    """Choosing or changing the layout is a person's decision, so they are asked."""
    if event["tool_name"] == "Bash":
        command = event["tool_input"].get("command", "")
        touched = pathlib.PurePath(layout.SETTINGS).name in command and WRITES.search(command)
    else:
        touched = os.path.realpath(target(event, project)) == os.path.realpath(os.path.join(project, layout.SETTINGS))
    if touched:
        ask("file-guard: this changes which folder layout is enforced here.")


# ---- what was there before

def state_file(event):
    folder = pathlib.Path(os.environ.get("CLAUDE_PLUGIN_DATA") or pathlib.Path(tempfile.gettempdir()) / "file-guard") / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (re.sub(r"\W", "_", event.get("session_id") or "none") + ".json")


def save(event, state):
    path = state_file(event)
    part = path.with_suffix(f".{os.getpid()}")
    part.write_text(json.dumps(state), encoding="utf-8")
    part.replace(path)


def before(event, chosen):
    """What was already out of place when this layout came into force in this session."""
    version = hashlib.sha256(chosen.text.encode()).hexdigest()
    try:
        state = json.loads(state_file(event).read_text(encoding="utf-8"))
        if state["version"] == version:
            return state
    except (FileNotFoundError, ValueError, KeyError):
        pass
    state = {"version": version, "problems": list(chosen.scan()), "readonly": chosen.readonly_files()}
    save(event, state)
    return state


# ---- events

def session_start(event, chosen):
    count = len(before(event, chosen)["problems"])
    text = f"{chosen.outline()}\nThis applies under {chosen.root}. Hooks refuse new files anywhere else in it. If nothing fits, ask the person where it should go."
    if count:
        text += f"\n{count} existing item(s) are outside the layout. Leave them unless asked to tidy up."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


def before_edit(event, chosen, project):
    path = target(event, project)
    state = before(event, chosen)
    if os.path.lexists(path):
        parts = chosen.relative(path)
        if parts and "/".join(parts) in chosen.readonly_files():
            deny(f"file-guard: {'/'.join(parts)} was not changed. Files there can be added but not edited. Write the new version somewhere else.")
        return
    problem = chosen.check(path)
    if problem and problem[0] not in state["problems"]:
        deny(f"file-guard: the file was not created.\n- {problem[1]}\nChoose the place that fits and write it there. If nothing fits, ask the person.")


def before_finish(event, chosen):
    state = before(event, chosen)
    found = chosen.scan()
    problems = [what for where, what in found.items() if where not in state["problems"]]
    now = chosen.readonly_files()
    problems += [f"{name} was {'changed' if name in now else 'moved or deleted'}, and files there must stay as they were. Restore it if you did this."
                 for name, stamp in state["readonly"].items() if now.get(name) != stamp]
    text = "\n".join("- " + p for p in problems[:SHOWN])
    if len(problems) > SHOWN:
        text += f"\n- and {len(problems) - SHOWN} more"
    state["repeats"] = state.get("repeats", 0) + 1 if text and text == state.get("last") else 1
    state["last"] = text
    given_up = problems and state["repeats"] > MAX_REPEATS
    if given_up:  # said once, then treated as if it had always been there
        state.update(problems=list(found), readonly=now)
    save(event, state)
    if given_up:
        tell_person(f"file-guard: still out of place after {MAX_REPEATS} tries. A person needs to look.\n{text}")
    elif problems:
        deny(f"file-guard: {len(problems)} item(s) added this session do not fit the {chosen.title} layout.\n{text}\n"
             "Move the ones you made, and fix any links to them. Do not move or delete anything you did not make; tell the person about it instead.")


def main():
    event = json.load(sys.stdin)
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    kind = event["hook_event_name"]
    try:
        if kind == "PreToolUse":
            guard_settings(event, project)
        chosen = layout.load(project)
        if chosen is None:
            return
        if kind == "SessionStart":
            session_start(event, chosen)
        elif kind == "PreToolUse" and event["tool_name"] == "Bash":
            before(event, chosen)  # so that what this command creates counts as new
        elif kind == "PreToolUse":
            before_edit(event, chosen, project)
        elif kind in ("Stop", "SubagentStop"):
            before_finish(event, chosen)
    except layout.BadSettings as e:
        if kind == "PreToolUse" and event["tool_name"] != "Bash":
            deny(f"file-guard cannot tell where files belong, so nothing was written. {e}")
        tell_person(f"file-guard is not checking anything. {e}")


if __name__ == "__main__":
    main()
