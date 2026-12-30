"""The hooks dragged into a project's .claude folder as the README says, and run the way settings.json runs them.

    python -m pytest tests/test_settings.py"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
SETTINGS = json.loads((REPO / "settings.json").read_text())["hooks"]
HOOKS = sorted(p.name for p in (REPO / "hooks").iterdir())
SHELL_TRUE = "import subprocess\n\n\ndef go(name):\n    subprocess.run(name, shell=True)\n"


class Project:
    def __init__(self, root):
        self.root, self.claude = root / "my project", root / "my project/.claude"
        shutil.copytree(REPO / "hooks", self.claude / "hooks", ignore=shutil.ignore_patterns("__pycache__", ".*_cache"))
        shutil.copy(REPO / "settings.json", self.claude)
        for kind in ("skills", "agents"):
            for folder in sorted((REPO / "hooks").glob(f"*/{kind}")):
                shutil.copytree(folder, self.claude / kind, dirs_exist_ok=True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        # As in a real session outside a plugin: no CLAUDE_PLUGIN_ROOT and no CLAUDE_PLUGIN_DATA.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        self.env.update(CLAUDE_PROJECT_DIR=str(self.root), CLAUDE_CONFIG_DIR=str(root / "home"), TMPDIR=str(root))

    def run(self, event, matched="", **given):
        """Every hook that settings.json starts for this event: [(exit code, output)]."""
        event = {"hook_event_name": event, "session_id": "s1", "cwd": str(self.root), **given}
        done = []
        for group in SETTINGS[event["hook_event_name"]]:
            if re.fullmatch(group.get("matcher") or ".*", matched):
                for hook in group["hooks"]:
                    out = subprocess.run(["sh", "-c", hook["command"]], input=json.dumps(event), env=self.env, cwd=self.root, capture_output=True, text=True)
                    done.append((out.returncode, out.stdout + out.stderr))
        assert done
        return done

    def tool(self, name, agent=None, **args):
        return self.run("PreToolUse", name, tool_name=name, tool_input=args, **({"agent_type": agent} if agent else {}))

    def write(self, path, content, **more):
        return self.tool("Write", file_path=str(self.root / path), content=content, **more)


def blocked(done, by):
    return any((code == 2 or '"deny"' in text or '"block"' in text) and by in text for code, text in done)


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path)


def test_settings_match_the_hooks():
    done = subprocess.run([sys.executable, REPO / "tools/build_settings.py", "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("path", ["python-guard/scripts/scan.py", "auto-lint/scripts/repo.py"])
def test_every_hook_here_is_left_out_of_code_checks(path):
    names = re.search(r"HOOK_FOLDERS = .*?\(\n(.*?)\)\)", (REPO / "hooks" / path).read_text(), re.S)[1]
    assert re.findall(r'"([^"]+)"', names) == HOOKS


def test_quiet_when_there_is_nothing_to_say(project):
    done = project.run("SessionStart") + project.write("notes.txt", "hello") + project.tool("Bash", command="ls") + project.run("Stop", last_assistant_message="Done.")
    assert [code for code, _ in done] == [0] * len(done), done
    assert not any("deny" in text or "block" in text for _, text in done), done
    assert not list(project.claude.rglob("__pycache__"))


@pytest.mark.parametrize("hook", HOOKS)
def test_settings_ignore_a_hook_that_is_not_there(project, hook):
    for other in HOOKS:
        if other != hook:
            shutil.rmtree(project.claude / "hooks" / other)
    done = project.run("SessionStart") + project.write("app.txt", "x") + project.run("Stop", last_assistant_message="Done.")
    assert all(code == 0 for code, _ in done), done
    shutil.rmtree(project.claude / "hooks" / hook)
    assert set(project.write("app.py", SHELL_TRUE)) == {(0, "")}


def test_a_broken_hook_still_blocks(project):
    (project.claude / "hooks/python-guard/scripts/guard.py").unlink()
    assert any(code == 2 for code, _ in project.write("notes.txt", "hello"))


def test_hooks_added_during_a_session_are_not_judged_as_project_code(project):
    (project.root / "ruff.toml").write_text('[lint]\nselect = ["ALL"]\n')
    before = {p: p.read_bytes() for p in project.claude.rglob("*.py")}
    done = project.run("Stop", last_assistant_message="Done.")  # no SessionStart, so nothing was there before
    assert all(code == 0 and "block" not in text for code, text in done), done
    assert before == {p: p.read_bytes() for p in project.claude.rglob("*.py")}
    (project.claude / "hooks/own.py").write_text(SHELL_TRUE)
    assert blocked(project.run("Stop", last_assistant_message="Done."), "own.py")


def test_python_guard(project):
    assert blocked(project.write("app.py", SHELL_TRUE), "python-guard")


def test_rust_guard(project):
    assert blocked(project.write("src/main.rs", 'fn main() { std::process::Command::new("sh"); }\n'), "shell-command")


def test_auto_lint(project):
    (project.root / "ruff.toml").write_text("")
    project.run("SessionStart")
    (project.root / "app.py").write_text("print(missing)\n")
    assert blocked([r for r in project.run("Stop", last_assistant_message="Done.") if "auto-lint" in r[1]], "F821")


def test_file_guard(project):
    (project.claude / "file-guard.json").write_text('{"layout": "para"}')
    assert blocked(project.write("stray.md", "x"), "file-guard")


def test_guard(project):
    skill = project.claude / "skills/file-layout/SKILL.md"
    done = project.run("UserPromptExpansion", command_name="approve", command_args="file-layout")
    assert any(json.loads(text or "{}").get("continue") is False and "approved, " in text for _, text in done)
    assert not blocked(project.tool("Skill", skill="file-layout"), "guard blocked")
    skill.write_text(skill.read_text() + "more\n")
    assert blocked(project.tool("Skill", skill="file-layout"), "/approve file-layout")


def test_citation_guard_checks_its_agents_only(project):
    claim = "Dogs are the best animals, and 90% of people agree.\n"
    for agent in (REPO / "hooks/citation-guard/agents").glob("*.md"):
        assert blocked(project.write("essay.md", claim, agent=agent.stem), "")
        for name in (agent.stem, f"citation-guard:{agent.stem}"):
            assert any(re.fullmatch(g["matcher"], name) for g in SETTINGS["SubagentStop"] if g.get("matcher"))
    assert not blocked(project.write("essay.md", claim), "")


def test_agent_memory(project):
    done = project.run("UserPromptSubmit", prompt="hi")
    assert any("Memories:" in text for _, text in done), done
    assert (project.root / ".context/memories/.gitignore").is_file()
    shutil.rmtree(project.claude / "hooks/agent-memory")
    shutil.rmtree(project.claude / "skills/agent-memory")
    assert not any("Memories:" in text for _, text in project.run("UserPromptSubmit", prompt="hi"))


def test_recursive_research_starts(project):
    done = subprocess.run([sys.executable, "-B", project.claude / "hooks/recursive-research/scripts/context_hook.py"], env=project.env, capture_output=True, text=True,
                          input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Read", "cwd": str(project.root), "tool_input": {"file_path": "a.md"}}))
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
