#!/usr/bin/env python3
"""Copy recursive-research from its own repository into context-engine.

    python3 tools/copy_recursive_research.py [branch, tag or folder]"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

SOURCE = "https://github.com/htank898/recursive-research"
PART = pathlib.Path(__file__).resolve().parent.parent / "context-engine/parts/recursive-research"
WANTED = (".claude-plugin/plugin.json", "README.md", "LICENSE", "recursive_research", "scripts", "skills")

# It may still call open-knowledge by its old name. The names on disk, such as .dot-context, are the same in both.
RENAMED = ((re.compile(r"tree/main/hooks/dot-context"), "tree/main/context-engine/parts/open-knowledge"),
           (re.compile(r"(?<![.\w])dot-context(?! copy)"), "open-knowledge"))


def main(wanted="main"):
    with tempfile.TemporaryDirectory() as folder:
        if pathlib.Path(wanted).is_dir():
            source = pathlib.Path(wanted)
        else:
            source = pathlib.Path(folder) / "repo"
            subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", wanted, SOURCE, source], check=True)
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source, check=True, capture_output=True, text=True).stdout
        shutil.rmtree(PART, ignore_errors=True)
        for name in WANTED:
            target = PART / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if (source / name).is_dir():
                shutil.copytree(source / name, target, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy(source / name, target)
        for path in PART.rglob("*"):
            if path.suffix in (".md", ".py"):
                text = path.read_text(encoding="utf-8")
                for old, new in RENAMED:
                    text = old.sub(new, text)
                path.write_text(text, encoding="utf-8")
        changed = subprocess.run(["git", "status", "--porcelain"], cwd=source, check=True, capture_output=True, text=True).stdout
        commit = commit.strip() + (" with changes that were not committed" if changed else "") + "\n"
        (PART / "COPIED_FROM").write_text(f"{SOURCE}\n{commit}")
    print(f"Copied {commit.strip()}. Now run python3 tools/build_bundle.py")


if __name__ == "__main__":
    main(*sys.argv[1:2])
