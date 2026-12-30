"""python -m pytest tests"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

HOOK = pathlib.Path(__file__).resolve().parent.parent.parent / "context-engine/parts/agent-memory" / "scripts/memory_hook.py"


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=folder, check=True, capture_output=True)


class Space:
    def __init__(self, tmp):
        self.home, self.project, self.data = tmp / "home", tmp / "my project", tmp / "data"
        self.home.mkdir()
        self.project.mkdir()
        git(self.project, "init", "-q")
        self.notes = self.project / ".context/memories"

    def hook(self, kind, session="s1", project=None, env=None, **event):
        project = project or self.project
        done = subprocess.run([sys.executable, HOOK], capture_output=True, text=True,
                              input=json.dumps({"hook_event_name": kind, "session_id": session, "cwd": str(project), **event}),
                              env={**os.environ, "CLAUDE_PROJECT_DIR": str(project), "CLAUDE_PLUGIN_DATA": str(self.data),
                                   "HOME": str(self.home), "USERPROFILE": str(self.home), **(env or {})})
        assert (done.returncode, done.stderr) == (0, "")
        return done.stdout

    def say(self, **more):
        out = self.hook("UserPromptSubmit", prompt="hi", **more)
        return json.loads(out)["hookSpecificOutput"]["additionalContext"]

    def stop(self, **more):
        return self.hook("Stop", **{"stop_hook_active": False, "background_tasks": [], **more})

    def memory(self, name="short.md", text="Wants short replies."):
        self.notes.mkdir(parents=True, exist_ok=True)
        (self.notes / name).write_text(f'---\ntype: Memory\ntitle: x\ndescription: "{text}"\n---\nbody\n')

    def thought(self, line="- May like tables. Seen 2026-12-30."):
        self.notes.mkdir(parents=True, exist_ok=True)
        (self.notes / "thoughts.md").write_text(f"---\ntype: Thoughts\n---\n{line}\n")


@pytest.fixture
def space(tmp_path):
    return Space(tmp_path)


def test_first_message_lists_everything_and_later_ones_are_short(space):
    space.memory()
    space.thought()
    first = space.say()
    assert "short.md: Wants short replies." in first and "May like tables" in first and "decide about each thought" in first
    later = space.say()
    assert "(memories: 1, thoughts: 1)" in later and "Wants short" not in later
    assert len(later) - len(str(space.notes)) < 330
    assert "short.md" in space.say(session="s2")


def test_starts_empty_without_a_review(space):
    first = space.say()
    assert "none yet" in first and "decide about" not in first


def test_git_never_sees_the_notes(space):
    space.say()
    space.memory()
    git(space.project, "add", "-A")
    shown = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=space.project, capture_output=True, text=True)
    assert shown.stdout == ""


def test_off_when_git_tracks_the_notes(space):
    space.memory()
    git(space.project, "add", "-f", ".context")
    out = json.loads(space.hook("UserPromptSubmit"))
    assert "git tracks" in out["systemMessage"] and "hookSpecificOutput" not in out
    assert space.hook("UserPromptSubmit") == space.stop() == space.hook("PreCompact") == ""


def test_stop_asks_only_after_a_while_without_notes(space):
    space.say()
    for _ in range(4):
        space.say()
        assert space.stop() == ""
    space.say()
    assert space.stop(stop_hook_active=True) == ""
    assert space.stop(background_tasks=[{"id": "1"}]) == ""
    assert space.stop(permission_mode="plan") == ""
    assert "Nothing was noted" in json.loads(space.stop())["hookSpecificOutput"]["additionalContext"]
    assert space.stop() == ""


def test_a_note_resets_the_count(space):
    for _ in range(6):
        space.say()
    space.memory()
    assert space.stop() == ""


def test_how_often_can_be_changed(space):
    space.say()
    space.say()
    assert space.stop(env={"AGENT_MEMORY_EVERY": "1"})
    for _ in range(9):
        space.say()
    assert space.stop(env={"AGENT_MEMORY_EVERY": "0"}) == ""


def test_compaction_carries_what_was_not_noted(space):
    space.memory()
    space.say()
    assert "Not noted yet" in space.hook("PreCompact", trigger="auto")
    after = space.say()
    assert "short.md" in after and "Not noted yet" in after
    assert "Not noted yet" not in space.say()


def test_a_worktree_shares_the_notes(space, tmp_path):
    git(space.project, "commit", "-q", "--allow-empty", "-m", "x")
    git(space.project, "worktree", "add", "-q", str(tmp_path / "tree"))
    space.memory()
    assert "short.md" in space.say(project=tmp_path / "tree")
    assert not (tmp_path / "tree/.context").exists()


def test_notes_stay_out_of_synced_folders(space):
    synced = space.home / "Library/CloudStorage/OneDrive-Work/Plans"
    synced.mkdir(parents=True)
    assert str(space.home / ".agent-memory/Plans-") in space.say(project=synced)
    assert not list(synced.iterdir())


def test_a_link_leading_elsewhere_is_not_followed(space, tmp_path):
    (tmp_path / "away").mkdir()
    (space.project / ".context").symlink_to(tmp_path / "away")
    space.say()
    assert not list((tmp_path / "away").iterdir())


def test_files_in_another_format(space):
    space.memory()
    (space.notes / "loose.md").write_text("no frontmatter")
    (space.notes / "copy.md").write_text('---\ntype: Markdown Document\ndescription: "x"\n---\n')
    first = space.say()
    assert "a description to: loose.md" in first and "copy.md" not in first


def test_long_lists_are_cut(space):
    for n in range(60):
        space.memory(f"m{n:02}.md", "x" * 900)
    assert "and 20 more" in space.say(session="long") and len(space.say(session="long2")) < 10_000
