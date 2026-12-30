"""The template project, run the way its settings.json runs it, with a stand-in for the claude command.

    python -m pytest tests/test_template.py"""
import json
import os
import pathlib
import re
import subprocess
import sys
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
FAKE = '''#!%s
import json, os, re, sys, time
prompt = sys.stdin.read()
open(os.path.join(os.environ["FAKE_LOG"], f"{time.time_ns()}-{os.getpid()}"), "w", encoding="utf-8").write(re.search("FOLDER: (.+)", prompt)[1])
files = prompt.split("FILES", 1)[1].split("\\n\\nOTHER FILES")[0].split("\\n\\nFOLDERS BENEATH")[0]
paths = prompt.split("PATHS\\n\\n")[-1].split("\\n\\n")[0].splitlines()
answer = {"files": [{"name": n, "description": "About " + n} for n in re.findall(r"^=== (.+)$", files, re.M)]}
if "one_line" in sys.argv[-1]:
    answer.update(one_line="Holds things", summary="A summary", where=[{"need": "Need", "path": p} for p in paths])
print(json.dumps({"is_error": False, "structured_output": answer, "total_cost_usd": 0.01}))
''' % sys.executable

SHELL = ["sh", "-c"] if os.name != "nt" else [r"C:\Program Files\Git\bin\bash.exe", "-c"]  # as Claude Code does


class Project:
    def __init__(self, tmp):
        self.root, self.log = tmp / "My project", tmp / "log"
        subprocess.run([sys.executable, REPO / "tools/build_template.py", self.root], check=True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        (tmp / "bin").mkdir()
        self.log.mkdir()
        self.stand_in(tmp / "bin")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        self.env.update(HOME=str(tmp), USERPROFILE=str(tmp), FAKE_LOG=str(self.log), CLAUDE_PROJECT_DIR=str(self.root), TMPDIR=str(tmp),
                        PATH=f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}")
        self.hooks = json.loads((self.root / ".claude/settings.json").read_text())["hooks"]

    def stand_in(self, folder):
        (folder / "claude").write_text(FAKE)
        (folder / "claude").chmod(0o755)
        if os.name == "nt":  # only an .exe can be started by name, and pip's tool for making one is part of Python
            from pip._vendor.distlib.scripts import ScriptMaker
            maker = ScriptMaker(None, str(folder))
            maker.executable, maker.variants = sys.executable, {""}
            (folder / "fake.py").write_text(FAKE)
            maker.script_template = "# -*- coding: utf-8 -*-\nimport runpy\nrunpy.run_path(%r, run_name='__main__')\n" % str(folder / "fake.py")
            maker.make("claude = fake:main")

    def write(self, path, text):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def run(self, event, matched="", **given):
        given = {"hook_event_name": event, "session_id": "s", "cwd": str(self.root), **given}
        [group] = self.hooks[event]
        if not re.fullmatch(group.get("matcher") or ".*", matched):
            return {}
        [hook] = group["hooks"]
        done = subprocess.run([*SHELL, hook["command"]], input=json.dumps(given), env=self.env, cwd=self.root, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout or "{}")

    def skill(self, name):
        return self.run("PreToolUse", "Skill", tool_name="Skill", tool_input={"skill": name}).get("hookSpecificOutput", {}).get("permissionDecision")

    def research(self):
        text = (self.root / ".claude/skills/recursive-research/SKILL.md").read_text()
        script = re.search(r'python3 -B "\$\{CLAUDE_SKILL_DIR\}(.*?)"', text)[1]
        done = subprocess.run([sys.executable, "-B", f"{self.root}/.claude/skills/recursive-research{script}", self.root], env=self.env, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr

    def asked(self, expected):
        """Which folders were described, once that many were or 20 seconds have passed."""
        end = time.time() + (20 if expected else 4)
        while time.time() < end and (not expected or len(list(self.log.iterdir())) < expected):
            time.sleep(0.2)
        time.sleep(1)
        logs = sorted(self.log.iterdir())
        found = [p.read_text(encoding="utf-8") for p in logs]
        for path in logs:
            path.unlink()
        return found


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path.resolve())


def test_skills_wait_for_approval(project):
    assert project.skill("agent-memory") == "deny"
    answer = project.run("UserPromptExpansion", command_name="guard", command_args="all approve")
    assert answer["continue"] is False and answer["stopReason"].count("approved, ") == len(list((project.root / ".claude/skills").iterdir()))
    assert project.skill("agent-memory") is None
    with open(project.root / ".claude/skills/agent-memory/SKILL.md", "a") as f:
        f.write("more\n")
    assert project.skill("agent-memory") == "deny"


def test_everything_stays_current(project):
    project.write("docs/prices.txt", "Flour costs 3 dollars")
    project.write("plans/2027/goals.txt", "Open a second shop")
    project.run("SessionStart", "startup", source="startup")
    assert "Memories:" in project.run("UserPromptSubmit", prompt="hi")["hookSpecificOutput"]["additionalContext"]
    project.run("Stop")
    assert project.asked(0) == []  # the first run is a person's to start
    project.research()
    assert sorted(project.asked(4)) == ["2027", "My project", "docs", "plans"]
    assert (project.root / ".context/recursive-research/docs/README.md").is_file()

    project.run("UserPromptSubmit", prompt="change the goals")
    subprocess.run("printf 'Open a third shop' > plans/2027/goals.txt", shell=True, cwd=project.root, check=True)
    ended = project.run("Stop")
    assert ended == {"systemMessage": "guard: 1 file(s) in this project changed during this turn.\n- changed: plans/2027/goals.txt"}
    assert project.asked(3)[0] == "2027"  # recursive-research still ran: then its parents, and not docs
    told = project.run("Stop").get("systemMessage", "")  # recursive-research may have written its READMEs by now
    assert "goals.txt" not in told and ".context" not in told
    assert project.asked(0) == []

    project.write("docs/prices.txt", "Flour costs 4 dollars")
    told = project.run("UserPromptSubmit", prompt="go on")["systemMessage"]
    assert "changed: docs/prices.txt" in told and ".context" not in told
    assert not list(project.root.rglob("__pycache__"))


def test_the_readme_and_skills_fit_a_project_copy(project):
    readme = (project.root / "README.md").read_text()
    skills = {p.name for p in (project.root / ".claude/skills").iterdir()}
    assert "six folders in `.claude/skills`" in readme and len(skills) == 6
    assert not [p for p in (project.root / ".claude").rglob("SKILL.md") if "CLAUDE_PLUGIN_ROOT" in p.read_text()]


def test_an_update_drops_the_old_skill_and_keeps_yours(project):
    project.write(".claude/skills/dot-context/SKILL.md", "old")
    project.write(".claude/skills/mine/SKILL.md", "mine")
    project.write(".claude/context-engine.json", '{"off": []}')
    subprocess.run([sys.executable, REPO / "tools/build_template.py", project.root], check=True)
    assert {p.name for p in (project.root / ".claude/skills").iterdir()} >= {"mine", "open-knowledge"}
    assert not (project.root / ".claude/skills/dot-context").exists()
    assert (project.root / ".claude/context-engine.json").read_text() == '{"off": []}'
