"""The runner that makes one plugin of context-engine's parts, with small stand-in parts.

    python -m pytest tests/test_bundle.py"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

import pytest

BUNDLE = pathlib.Path(__file__).resolve().parent.parent / "context-engine"
ROOT = "${CLAUDE_PLUGIN_ROOT}"


class Bundle:
    in_project = False  # run as a copy in .claude/hooks, not as a plugin

    def __init__(self, tmp):
        self.folder, self.project, self.home = tmp / "bundle", tmp / "project", tmp / "home"
        for folder in (self.folder, self.project / ".claude", self.home):
            folder.mkdir(parents=True)
        shutil.copy(BUNDLE / "run.py", self.folder)

    def part(self, name, code, event="PreToolUse", matcher=None, **more):
        """A part whose hook is this code. It can use event, settings and say()."""
        folder = self.folder / "parts" / name
        (folder / ".claude-plugin").mkdir(parents=True)
        (folder / "hook.py").write_text(
            "import json, os, sys, time\nevent = json.load(sys.stdin)\n"
            "settings = json.loads(os.environ['CONTEXT_ENGINE_SETTINGS'])\n"
            f"def say(**extra): print(json.dumps({{'hookSpecificOutput': {{'hookEventName': '{event}', **extra}}}}))\n"
            f"open({str(self.folder / 'ran')!r}, 'a').write('{name} ')\n" + code)
        handler = {"type": "command", "command": "python3", "args": [f"{ROOT}/hook.py"], **more}
        group = {"hooks": [handler], **({"matcher": matcher} if matcher else {})}
        (folder / ".claude-plugin/plugin.json").write_text(json.dumps({"name": name, "hooks": {event: [group]}}))

    def run(self, event="PreToolUse", **given):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.project), "CLAUDE_CONFIG_DIR": str(self.home),
               "CLAUDE_PLUGIN_DATA": str(self.home / "data"), "CLAUDE_PLUGIN_ROOT": str(self.folder)}
        if self.in_project:
            del env["CLAUDE_PLUGIN_ROOT"], env["CLAUDE_PLUGIN_DATA"]
        event = {"hook_event_name": event, "session_id": "s", "cwd": str(self.project), **given}
        done = subprocess.run([sys.executable, self.folder / "run.py"], input=json.dumps(event), env=env, capture_output=True, text=True)
        self.code, self.err = done.returncode, done.stderr
        return json.loads(done.stdout) if done.stdout.startswith("{") else done.stdout

    @property
    def ran(self):
        path = self.folder / "ran"
        return path.read_text().split() if path.exists() else []


@pytest.fixture
def bundle(tmp_path):
    return Bundle(tmp_path)


def test_parts_run_in_order_and_everything_they_say_arrives(bundle):
    for name in ("agent-memory", "recursive-research", "open-knowledge", "guard"):
        bundle.part(name, f"say(additionalContext='from {name}')", "SessionStart")
    answer = bundle.run("SessionStart")
    assert bundle.ran == ["guard", "open-knowledge", "recursive-research", "agent-memory"]
    assert answer["hookSpecificOutput"] == {"hookEventName": "SessionStart", "additionalContext": "from guard\n\nfrom open-knowledge\n\nfrom recursive-research\n\nfrom agent-memory"}


def test_a_refusal_wins_and_ends_it(bundle):
    bundle.part("guard", "say(permissionDecision='deny', permissionDecisionReason='changed')")
    bundle.part("open-knowledge", "say(permissionDecision='allow')")
    assert bundle.run(tool_name="Read")["hookSpecificOutput"]["permissionDecisionReason"] == "changed"
    assert bundle.ran == ["guard"]


@pytest.mark.parametrize("first, second", [("ask", "allow"), ("allow", "ask")])
def test_a_later_part_cannot_loosen_what_an_earlier_one_asks(bundle, first, second):
    bundle.part("guard", f"say(permissionDecision='{first}', permissionDecisionReason='{first}')")
    bundle.part("open-knowledge", f"say(permissionDecision='{second}', permissionDecisionReason='{second}')")
    special = bundle.run(tool_name="Read")["hookSpecificOutput"]
    assert (special["permissionDecision"], special["permissionDecisionReason"]) == ("ask", "ask")


def test_exit_2_blocks(bundle):
    bundle.part("guard", "sys.exit('no') if 0 else (print('no', file=sys.stderr), sys.exit(2))")
    bundle.run(tool_name="Read")
    assert bundle.code == 2 and "no" in bundle.err


@pytest.mark.parametrize("code", ["raise ValueError('broken')", "print('{not json')", "time.sleep(9)"])
def test_a_failure_blocks_only_if_the_part_says_so(bundle, code):
    bundle.part("open-knowledge", code, timeout=1)
    bundle.run(tool_name="Read")
    assert bundle.code == 0
    bundle.part("guard", code, timeout=1, onFailure="block")
    bundle.run(tool_name="Read")
    assert bundle.code == 2 and "guard failed" in bundle.err


def test_a_failure_is_shown_and_the_rest_still_runs(bundle):
    bundle.part("open-knowledge", "raise ValueError('broken')", "SessionStart")
    bundle.part("agent-memory", "say(additionalContext='notes')", "SessionStart")
    answer = bundle.run("SessionStart")
    assert "open-knowledge failed" in answer["systemMessage"] and answer["hookSpecificOutput"]["additionalContext"] == "notes"


def test_matchers_are_those_of_each_part(bundle):
    bundle.part("guard", "", matcher="Skill|Bash")
    bundle.part("open-knowledge", "", matcher="Read|Write")
    bundle.part("agent-memory", "", matcher="mcp__.*")
    bundle.run(tool_name="Read")
    bundle.run(tool_name="mcp__x__y")
    bundle.run(tool_name="ReadMore")
    assert bundle.ran == ["open-knowledge", "agent-memory"]


def test_sent_back_at_stop_leaves_the_rest_for_the_next_stop(bundle):
    bundle.part("open-knowledge", "print(json.dumps({'decision': 'block', 'reason': 'move it'}) if not event.get('stop_hook_active') else '')", "Stop")
    bundle.part("agent-memory", "say(additionalContext='anything to note?')", "Stop")
    assert bundle.run("Stop") == {"decision": "block", "reason": "move it"}
    assert "additionalContext" in bundle.run("Stop", stop_hook_active=True)["hookSpecificOutput"]


def test_a_message_at_stop_does_not_keep_the_rest_from_running(bundle):
    bundle.part("guard", "print(json.dumps({'systemMessage': 'changed: a.txt'}))", "Stop")
    for name in ("open-knowledge", "recursive-research"):
        bundle.part(name, "", "Stop")
    assert bundle.run("Stop") == {"systemMessage": "changed: a.txt"}
    assert bundle.ran == ["guard", "open-knowledge", "recursive-research"]


def test_background_part_does_not_hold_anything_up(bundle):
    bundle.part("recursive-research", f"time.sleep(2); open({str(bundle.home / 'done')!r}, 'w').write(event['cwd'])", "Stop", **{"async": True})
    start = time.time()
    bundle.run("Stop")
    assert time.time() - start < 1.5
    time.sleep(3)
    assert (bundle.home / "done").read_text() == str(bundle.project)


def test_summary_instructions_stay_plain_text(bundle):
    bundle.part("agent-memory", "print('List what was not noted.')", "PreCompact")
    assert bundle.run("PreCompact").strip() == "List what was not noted."


def test_a_long_text_does_not_push_out_another(bundle):
    bundle.part("open-knowledge", "say(additionalContext='x' * 20000)", "SessionStart")
    bundle.part("agent-memory", "say(additionalContext='notes')", "SessionStart")
    text = bundle.run("SessionStart")["hookSpecificOutput"]["additionalContext"]
    assert len(text) < 10_000 and text.endswith("notes")


def test_settings_from_home_and_project(bundle):
    bundle.part("recursive-research", "say(additionalContext=json.dumps(settings))", "SessionStart")
    (bundle.home / "context-engine.json").write_text('{"recursive-research": {"model": "haiku", "auto": false}}')
    (bundle.project / ".claude/context-engine.json").write_text('{"recursive-research": {"model": "sonnet"}}')
    assert json.loads(bundle.run("SessionStart")["hookSpecificOutput"]["additionalContext"]) == {"model": "sonnet", "auto": False}


def test_a_project_can_turn_off_a_part_but_never_guard(bundle):
    bundle.part("guard", "say(additionalContext=json.dumps(settings))", "SessionStart")
    bundle.part("agent-memory", "", "SessionStart")
    mine, theirs = bundle.home / "context-engine.json", bundle.project / ".claude/context-engine.json"
    theirs.write_text('{"off": ["guard", "agent-memory"], "guard": {"skills": false}}')
    assert bundle.run("SessionStart")["hookSpecificOutput"]["additionalContext"] == "{}"
    assert bundle.ran == ["guard"]
    mine.write_text('{"off": ["guard"]}')
    bundle.run("SessionStart")
    assert bundle.ran == ["guard"]


def test_settings_with_the_old_name_of_open_knowledge_still_count(bundle):
    bundle.part("open-knowledge", "say(additionalContext=json.dumps(settings))", "SessionStart")
    (bundle.home / "context-engine.json").write_text('{"dot-context": {"a": 1}}')
    assert bundle.run("SessionStart")["hookSpecificOutput"]["additionalContext"] == '{"a": 1}'
    (bundle.project / ".claude/context-engine.json").write_text('{"off": ["dot-context"]}')
    assert not bundle.run("SessionStart")


@pytest.mark.parametrize("text", ["{", "[]", '{"guard": 1}', '{"off": "guard"}'])
def test_unreadable_settings_are_reported_and_guard_still_runs(bundle, text):
    bundle.part("guard", "", "SessionStart")
    (bundle.home / "context-engine.json").write_text(text)
    assert "is not used" in bundle.run("SessionStart")["systemMessage"]
    assert bundle.ran == ["guard"]


def test_each_part_keeps_its_own_data(bundle):
    bundle.part("guard", "say(additionalContext=os.environ['CLAUDE_PLUGIN_DATA'])", "SessionStart")
    assert bundle.run("SessionStart")["hookSpecificOutput"]["additionalContext"] == str(bundle.home / "data/guard")


def test_a_shell_command_and_a_session_start_matcher(bundle):
    bundle.part("recursive-research", "", "SessionStart", "startup|resume")
    manifest = bundle.folder / "parts/recursive-research/.claude-plugin/plugin.json"
    given = json.loads(manifest.read_text())
    handler = given["hooks"]["SessionStart"][0]["hooks"][0]
    del handler["args"]
    handler["command"] = f'python3 "{ROOT}/hook.py"'
    manifest.write_text(json.dumps(given))
    bundle.run("SessionStart", source="compact")
    assert bundle.ran == []
    bundle.run("SessionStart", source="startup")
    assert bundle.ran == ["recursive-research"]


def test_a_copy_in_a_project_leaves_the_work_to_an_installed_plugin(bundle):
    bundle.part("guard", "say(additionalContext=str(os.environ.get('CLAUDE_PLUGIN_ROOT')))", "SessionStart")
    bundle.in_project = True
    assert bundle.run("SessionStart")["hookSpecificOutput"]["additionalContext"] == "None"
    (bundle.home / "plugins").mkdir()
    (bundle.home / "plugins/installed_plugins.json").write_text('{"plugins": {"context-engine@x": [{}]}}')
    for on, answer in ((True, False), (False, True)):
        (bundle.home / "settings.json").write_text(json.dumps({"enabledPlugins": {"context-engine@x": on}}))
        assert bool(bundle.run("SessionStart")) is answer


# ---- start.ps1, in every shell that Claude Code uses for hooks

SHELLS = [["sh", "-c"]] if os.name != "nt" else [[r"C:\Program Files\Git\bin\bash.exe", "-c"], ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command"],
                                                 ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command"]]


def start(shell, bundle, raw, **env):
    shutil.copy(BUNDLE / "start.ps1", bundle.folder)
    line = '. "${CLAUDE_PLUGIN_ROOT}/start.ps1"'
    if "-Command" in shell:
        line = line.replace("${CLAUDE_PLUGIN_ROOT}", "${env:CLAUDE_PLUGIN_ROOT}")  # as Claude Code does
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(bundle.project), "CLAUDE_CONFIG_DIR": str(bundle.home), "CLAUDE_PLUGIN_ROOT": str(bundle.folder), **env}
    return subprocess.run([shutil.which(shell[0]), *shell[1:], line], input=raw.encode(), env=env, capture_output=True, timeout=60)


@pytest.mark.parametrize("shell", SHELLS, ids=lambda s: pathlib.PureWindowsPath(s[0]).stem)
def test_start_passes_everything_on(bundle, shell):
    bundle.part("guard", "say(additionalContext=event['prompt'])", "UserPromptSubmit")
    event = {"hook_event_name": "UserPromptSubmit", "session_id": "s", "cwd": str(bundle.project), "prompt": "Zürich costs 3 € 你好"}
    done = start(shell, bundle, json.dumps(event, ensure_ascii=False))
    assert (done.returncode, done.stderr) == (0, b"")
    assert json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] == event["prompt"]


@pytest.mark.parametrize("shell", SHELLS, ids=lambda s: pathlib.PureWindowsPath(s[0]).stem)
def test_start_keeps_a_refusal(bundle, shell):
    bundle.part("guard", "print('no', file=sys.stderr); sys.exit(2)")
    done = start(shell, bundle, json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Read", "cwd": str(bundle.project)}))
    assert done.returncode == 2 and b"no" in done.stderr


@pytest.mark.parametrize("shell", SHELLS, ids=lambda s: pathlib.PureWindowsPath(s[0]).stem)
def test_start_says_that_python_is_missing(bundle, shell):
    done = start(shell, bundle, "{}", PATH=str(bundle.project))
    assert done.returncode == 1 and b"needs Python 3.10" in done.stderr
