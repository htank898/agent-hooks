"""python -m pytest tests"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent / "hooks/file-guard"
sys.path.insert(0, str(ROOT / "scripts"))
import layout  # noqa: E402

FITS = {
    "ace": ["Atlas/Maps/Home.md", "Atlas/note.md", "Calendar/2026/2026-12-28.md", "Efforts/On/Book/draft.md", "Efforts/Sleeping/old.md",
            "README.md", "CLAUDE.md", ".obsidian/app.json", "Efforts/README.md", "Atlas/.trash/x.md"],
    "para": ["Projects/Website/plan.md", "Areas/Health/2026/log.md", "Resources/Rust/links.md", "Archives/Old site/a/b/c.txt"],
    "johnny-decimal": ["10-19 Life/11 Travel/11.01 Passport/scan.pdf", "10-19 Life/11 Travel/11.01 Passport/2026 renewal/form.pdf",
                       "00-09 System/00 Index/00.00 Index/index.md", "10-19 Life/README.md"],
    "zettelkasten": ["202006110955 Title.md", "20200611095512.md", "Attachments/2020/figure.png"],
    "data-science": ["data/raw/a.csv", "data/processed/x/y.parquet", "notebooks/1.0-jqp-first-look.ipynb", "pyproject.toml", "reports/figures/a.png"],
}
MISPLACED = {
    "ace": ["note.md", "Notes/a.md", "atlas/a.md", "Efforts/plan.md", "Efforts/Someday/plan.md"],
    "para": ["todo.md", "Inbox/a.md", "Projects/loose.md", "projects/Website/plan.md"],
    "johnny-decimal": ["note.md", "10-19 Life/note.md", "10-19 Life/11 Travel/scan.pdf", "10-19 Life/21 Travel/21.01 A/x.md", "10-20 Life/11 A/11.01 B/x.md",
                       "10-19 Life/11 Travel/12.01 Passport/x.md", "10-19 Life/11 Travel/11.1 Passport/x.md", "10-19 Life/11 Travel/11.01 Passport/a/b/x.md"],
    "zettelkasten": ["Title.md", "2020 Title.md", "2020061109551 Title.md", "Ideas/202006110955 Title.md", "202006110955 picture.png"],
    "data-science": ["analysis.py", "data/a.csv", "data/clean/a.csv", "notebooks/Untitled.ipynb", "mypkg/a.py"],
}


def cases(table):
    return [(name, path) for name, paths in table.items() for path in paths]


@pytest.fixture
def space(tmp_path):
    root = tmp_path / "space"
    root.mkdir()
    return root


def choose(space, name, **settings):
    (space / ".claude").mkdir(exist_ok=True)
    (space / layout.SETTINGS).write_text(json.dumps({"layout": name, **settings}))


def make(root, *paths, text="x"):
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def run(root, kind, tool=None, session="s1", **args):
    event = {"session_id": session, "cwd": str(root), "hook_event_name": kind, **({"tool_name": tool, "tool_input": args} if tool else {})}
    return subprocess.run([sys.executable, ROOT / "scripts/guard.py"], input=json.dumps(event), capture_output=True, text=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(root), "CLAUDE_PLUGIN_DATA": str(root.parent / "cache")})


def write(root, path, tool="Write"):
    return run(root, "PreToolUse", tool, file_path=str(root / path), content="x")


def test_every_layout_has_cases():
    assert set(FITS) == set(MISPLACED) == set(layout.names())


@pytest.mark.parametrize("name,path", cases(FITS))
def test_fits(space, name, path):
    choose(space, name)
    done = write(space, path)
    assert (done.returncode, done.stdout) == (0, ""), done.stderr
    make(space, path)
    assert not layout.load(space).scan()


@pytest.mark.parametrize("name,path", cases(MISPLACED))
def test_misplaced_is_refused_and_found_afterwards(space, name, path):
    choose(space, name)
    run(space, "SessionStart")
    assert write(space, path).returncode == 2
    make(space, path)
    done = run(space, "Stop")
    assert done.returncode == 2 and path.split("/")[0] in done.stderr


def test_no_settings_means_no_opinion(space):
    assert write(space, "anything/at all.md").returncode == 0
    done = run(space, "SessionStart")
    assert (done.returncode, done.stdout) == (0, "")
    assert run(space, "Stop").returncode == 0


def test_refusal_says_where_it_could_go(space):
    choose(space, "para")
    message = write(space, "project/a.md").stderr
    assert "Did you mean Projects/?" in message and "short-term efforts" in message


def test_session_start_describes_the_layout(space):
    choose(space, "ace")
    make(space, "old/a.md", "old/b.md")
    text = json.loads(run(space, "SessionStart").stdout)["hookSpecificOutput"]["additionalContext"]
    assert "Simmering/" in text and "1 existing item" in text


def test_what_was_there_before_is_left_alone(space):
    choose(space, "ace")
    make(space, "old/a.md")
    run(space, "SessionStart")
    assert write(space, "old/a.md", "Edit").returncode == 0
    assert write(space, "old/b.md").returncode == 0
    assert run(space, "Stop").returncode == 0


def test_layout_chosen_mid_session_starts_from_what_is_there(space):
    run(space, "SessionStart")
    make(space, "old/a.md")
    choose(space, "ace")
    run(space, "PreToolUse", "Bash", command="mkdir new")
    (space / "new").mkdir()
    done = run(space, "Stop")
    assert done.returncode == 2 and "new/" in done.stderr and "old/" not in done.stderr


def test_stop_gives_up_and_says_it_once(space):
    choose(space, "ace")
    run(space, "SessionStart")
    make(space, "stray.md")
    assert [run(space, "Stop").returncode for _ in range(2)] == [2, 2]
    assert "stray.md" in json.loads(run(space, "Stop").stdout)["systemMessage"]
    done = run(space, "Stop")
    assert (done.returncode, done.stdout) == (0, "")


def test_numbers_are_used_once(space):
    choose(space, "johnny-decimal")
    make(space, "10-19 Life/11 Travel/11.01 Passport/a.md")
    assert write(space, "10-19 Life/11 Travel/11.01 Visa/a.md").returncode == 2
    assert write(space, "10-19 Work/12 Clients/12.01 A/a.md").returncode == 2
    assert write(space, "10-19 Life/11 Travel/11.02 Visa/a.md").returncode == 0
    choose(space, "zettelkasten")
    make(space, "202006110955 One.md")
    assert write(space, "202006110955 Two.md").returncode == 2


def test_raw_data_is_added_never_changed(space):
    choose(space, "data-science")
    make(space, "data/raw/2026/a.csv")
    run(space, "SessionStart")
    assert write(space, "data/raw/2026/a.csv", "Edit").returncode == 2
    assert write(space, "data/raw/2026/b.csv").returncode == 0
    make(space, "data/raw/2026/b.csv")
    assert run(space, "Stop").returncode == 0
    make(space, "data/raw/2026/a.csv", text="changed")
    assert "was changed" in run(space, "Stop").stderr
    (space / "data/raw/2026/a.csv").unlink()
    assert "moved or deleted" in run(space, "Stop").stderr


def test_settings(space):
    choose(space, "ace", root="vault", rename={"On": "🔥 On fire", "Simmering": "Heating up"}, also=["Inbox/", "Home.md"], ignore=["*.canvas", "Exports/*"])
    for path in ["vault/Efforts/🔥 On fire/a.md", "vault/Efforts/Heating up/a.md", "vault/Inbox/a.md", "vault/Home.md", "vault/x.canvas", "elsewhere/a.md"]:
        assert write(space, path).returncode == 0, path
    for path in ["vault/Efforts/On/a.md", "vault/Efforts/Simmering/a.md", "vault/Inbox"]:
        assert write(space, path).returncode == 2, path


def test_own_layout(space):
    choose(space, {"files": [], "folders": {"src": {"files": ["*.ts"]}, "docs": {"folders": {}}}})
    assert write(space, "src/a.ts").returncode == 0
    assert write(space, "src/a.js").returncode == 2
    assert write(space, "docs/deep/a.md").returncode == 2


@pytest.mark.parametrize("settings", ["{", "[]", "{}", '{"layout": "nope"}', '{"layout": "ace", "typo": 1}', '{"layout": "ace", "rename": {"Nope": "x"}}',
                                      '{"layout": {"folder": {}}}', '{"layout": {"files": ["^("]}}'])
def test_broken_settings_are_reported(space, settings):
    choose(space, "ace")
    (space / layout.SETTINGS).write_text(settings)
    done = write(space, "Atlas/a.md")
    assert done.returncode == 2 and "file-guard" in done.stderr and "Traceback" not in done.stderr
    assert "not checking" in json.loads(run(space, "SessionStart").stdout)["systemMessage"]


def test_changing_the_settings_asks_a_person(space):
    def decision(done):
        return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"]
    assert decision(write(space, layout.SETTINGS)) == "ask"
    choose(space, "ace")
    assert decision(write(space, layout.SETTINGS, "Edit")) == "ask"
    assert decision(run(space, "PreToolUse", "Bash", command=f"rm {layout.SETTINGS}")) == "ask"
    assert run(space, "PreToolUse", "Bash", command=f"cat {layout.SETTINGS}").stdout == ""


def test_git_ignored_files_are_not_judged(space):
    subprocess.run(["git", "init", "-q", space], check=True)
    make(space, ".gitignore", text="node_modules/\n*.log\n")
    choose(space, "ace")
    run(space, "SessionStart")
    make(space, "node_modules/a/index.js", "debug.log")
    assert run(space, "Stop").returncode == 0
    assert write(space, "node_modules/b.js").returncode == 0
    assert write(space, "debug2.log").returncode == 0


def test_check_command(space):
    make(space, "Atlas/a.md", "stray.md")
    command = [sys.executable, ROOT / "scripts/check.py"]
    done = subprocess.run([*command, space, "--layout", "ace"], capture_output=True, text=True)
    assert done.returncode == 1 and "stray.md" in done.stdout and "1 item(s)" in done.stdout
    assert subprocess.run([*command, space], capture_output=True).returncode == 1
    assert "[para]" in subprocess.run([*command, "--list"], capture_output=True, text=True).stdout
