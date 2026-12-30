"""Git snapshots of the working tree, and a copy of the project as it was when the session began."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

# This repo's own hooks, when they were dragged into a project. They are not that project's code.
HOOK_FOLDERS = tuple(f".claude/hooks/{name}/" for name in (
    "agent-memory", "auto-lint", "citation-guard", "file-guard", "python-guard", "recursive-research", "rust-guard", "skill-guard"))
MAX_LINKS = 2000
CACHES = ("_cache", ".tsbuildinfo", ".eslintcache")


def git(root: str, *args: str, env: dict | None = None) -> str | None:
    try:
        done = subprocess.run(["git", "-C", root, "-c", "core.quotePath=false", *args], capture_output=True,
                              text=True, errors="surrogateescape", env=env, timeout=120, check=False)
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


def last_commit(root: str) -> str:
    """The tree of the last commit, or the empty tree before the first one."""
    tree = git(root, "rev-parse", "--verify", "--quiet", "HEAD^{tree}")
    return (tree or git(root, "hash-object", "-t", "tree", "-w", "/dev/null") or "").strip()


def show(root: str, tree: str, path: str) -> str | None:
    return git(root, "show", f"{tree}:{path}")


def differing(root: str, old: str, new: str) -> set[str]:
    out = git(root, "diff", "--name-only", "--no-renames", "-z", old, new) or ""
    return {name for name in out.split("\0") if name}


def changed(root: str, base: str, now: str) -> set[str]:
    """Files that differ from the session's start, minus those that a pull brought in."""
    names = differing(root, base, now)
    for ref in ("@{upstream}", "origin/HEAD"):
        theirs = git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}")
        if theirs and names:
            names &= differing(root, theirs.strip(), now)
    return {name for name in names if not name.startswith(HOOK_FOLDERS)}


def check_out(root: str, tree: str, target: str) -> None:
    """Write a tree to target, and link what git ignores (node_modules, vendor, target) into it."""
    if not os.path.isdir(target):
        partial = tempfile.mkdtemp(dir=os.path.dirname(target))
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(partial, ".auto-lint-index")}
        if git(root, "read-tree", tree, env=env) is None or \
                git(root, "checkout-index", "--all", f"--prefix={partial}/", env=env) is None:
            shutil.rmtree(partial, ignore_errors=True)
            raise OSError("could not write a copy of the project as it was at the start")
        os.remove(env["GIT_INDEX_FILE"])
        os.rename(partial, target)
    ignored = git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z") or ""
    for name in ignored.split("\0")[:MAX_LINKS]:
        name = name.rstrip("/")
        link = os.path.join(target, name)
        if name and not name.endswith(CACHES) and not os.path.lexists(link) and os.path.isdir(os.path.dirname(link)):
            os.symlink(os.path.join(root, name), link)
