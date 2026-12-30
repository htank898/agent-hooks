#!/usr/bin/env python3
"""Make the template project: what is in template/, plus context-engine inside it.

    python3 tools/build_template.py FOLDER

In a folder that has the template already, it only replaces the copy of context-engine."""
import pathlib
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent


def build(target):
    # A plugin in .claude/skills loads from the project itself, with nothing to install.
    plugin = target / ".claude/skills/context-engine"
    if not plugin.exists():
        shutil.copytree(REPO / "template", target, dirs_exist_ok=True)
    shutil.rmtree(plugin, ignore_errors=True)
    shutil.copytree(REPO / "hooks/context-engine", plugin, ignore=shutil.ignore_patterns("__pycache__"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(pathlib.Path(sys.argv[1]))
