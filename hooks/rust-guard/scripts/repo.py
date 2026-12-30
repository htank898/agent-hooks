"""Snapshots of the working tree, so that only lines changed in this session are judged."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile

_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def git(root: str, *args: str, env: dict | None = None) -> str | None:
    try:
        done = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,
                              errors="replace", env=env, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def root_of(cwd: str) -> str | None:
    out = git(cwd, "rev-parse", "--show-toplevel")
    return out.strip() if out else None


def snapshot(root: str) -> str | None:
    """Write the working tree, untracked files included, as a git tree. Leaves the index alone."""
    index = git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "index")
        if index and os.path.exists(index.strip()):
            shutil.copyfile(index.strip(), copy)
        env = {**os.environ, "GIT_INDEX_FILE": copy}
        if git(root, "add", "-A", env=env) is None:
            return None
        tree = git(root, "write-tree", env=env)
    return tree.strip() if tree else None


def show(root: str, tree: str | None, path: str) -> str | None:
    return git(root, "show", f"{tree}:{path}") if tree else None


def changed_lines(root: str, old: str, new: str) -> dict[str, set[int]]:
    out = git(root, "-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff",
              "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", old, new) or ""
    result: dict[str, set[int]] = {}
    current = None
    for line in out.splitlines():
        if line.startswith("+++ "):
            current = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
            if current:
                result[current] = set()
        elif current and (hunk := _HUNK.match(line)):
            start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
            result[current].update(range(start, start + count))
    return result


def session_lines(root: str, base: str, now: str) -> dict[str, set[int]]:
    """Lines that differ from the session's start, minus lines that a pull brought in."""
    lines = changed_lines(root, base, now)
    for ref in ("@{upstream}", "origin/HEAD"):
        commit = git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}")
        if not commit or not lines:
            continue
        theirs = changed_lines(root, commit.strip(), now)
        lines = {path: hit & theirs.get(path, set()) for path, hit in lines.items()}
    return {path: hit for path, hit in lines.items() if hit}
