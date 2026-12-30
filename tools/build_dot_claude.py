#!/usr/bin/env python3
"""Build dot-claude/, the drag-and-drop copy of every hook, from plugins/.

    python3 tools/build_dot_claude.py           write it
    python3 tools/build_dot_claude.py --check   exit with 1 if it is out of date

Edit the plugins, never dot-claude/hooks, skills, agents or settings.json."""
import filecmp
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "dot-claude"
BUILT = ("hooks", "skills", "agents", "settings.json")
LEFT_OUT = {".claude-plugin", ".gitignore", "LICENSE", "docs", "hooks", "tests", "README.md"}
ROOT = "${CLAUDE_PLUGIN_ROOT}"

# Outside a plugin, nothing puts the plugin's name in front of its skills and agents. The hooks also sit inside the
# project there, so the two that check a project's code have to leave these folders out. HOOK_FOLDERS is filled in below.
CHANGES = {
    "python-guard": {
        "scripts/scan.py": [("def excluded(path):\n", "def excluded(path):\n    if path.startswith(HOOK_FOLDERS):\n        return True\n")],
    },
    "auto-lint": {
        "scripts/repo.py": [("    return names\n\n\ndef check_out", "    return {name for name in names if not name.startswith(HOOK_FOLDERS)}\n\n\ndef check_out")],
    },
    "citation-guard": {
        "scripts/citelib.py": [('"citation-guard:', '"')],
        "scripts/ask.py": [('"--plugin-dir", str(plugin), ', ""), ('"citation-guard:', '"')],
    },
    "skill-guard": {
        "scripts/guard.py": [("skill-guard:approve", "skill-guard-approve")],
        "skills/approve/SKILL.md": [("name: approve", "name: skill-guard-approve")],
    },
}
SKILL_NAMES = {("skill-guard", "approve"): "skill-guard-approve"}


def target(plugin, rel):
    """Where a plugin's file goes, or None for one that only a plugin needs."""
    first = rel.parts[0]
    if first in LEFT_OUT:
        return None
    if first == "agents":
        return rel
    if first == "skills":
        return pathlib.Path("skills", SKILL_NAMES.get((plugin, rel.parts[1]), rel.parts[1]), *rel.parts[2:])
    return pathlib.Path("hooks", plugin, rel)


def copy_plugin(plugin, out, plugins):
    source = REPO / "plugins" / plugin
    # New files count before they are committed, but nothing git ignores does.
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=source, capture_output=True, text=True, check=True)
    changes = dict(CHANGES.get(plugin, {}))
    for rel in sorted(pathlib.Path(n) for n in set(listed.stdout.split("\0")) if n and (source / n).is_file()):
        goes_to = target(plugin, rel)
        if goes_to is None:
            continue
        path = out / goes_to
        if path.exists():
            sys.exit(f"Two plugins both have {goes_to}")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source / rel, path)
        swaps = list(changes.pop(rel.as_posix(), []))
        for old, _ in swaps:
            if old not in path.read_text(encoding="utf-8"):
                sys.exit(f"{plugin}/{rel} no longer contains {old!r}. Update CHANGES.")
        if rel.suffix == ".md":
            swaps.append((ROOT, f"${{CLAUDE_PROJECT_DIR}}/.claude/hooks/{plugin}"))
        if swaps:
            text = path.read_text(encoding="utf-8")
            for old, new in swaps:
                text = text.replace(old, new.replace("HOOK_FOLDERS", repr(tuple(f".claude/hooks/{p}/" for p in plugins))))
            path.write_text(text, encoding="utf-8")
    if changes:
        sys.exit(f"{plugin} no longer has {', '.join(changes)}. Update CHANGES.")


def command(plugin, handler):
    """The hook as a command that does nothing while its folder is not there, so settings.json can list every hook."""
    script, *args = handler["args"]
    if handler["command"] != "python3" or not script.startswith(ROOT + "/"):
        sys.exit(f"{plugin}: don't know how to run {handler}")
    folder = f"$CLAUDE_PROJECT_DIR/.claude/hooks/{plugin}"
    words = ["exec", "python3", "-B", f'"{folder}{script.removeprefix(ROOT)}"', *args]
    return {**{k: v for k, v in handler.items() if k != "args"}, "command": f'[ ! -d "{folder}" ] || {" ".join(words)}'}


def hook_settings(plugins):
    events = {}
    for plugin in plugins:
        folder = REPO / "plugins" / plugin
        for event, groups in json.loads((folder / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"].items():
            for group in groups:
                group = {**group, "hooks": [command(plugin, h) for h in group["hooks"]]}
                if group.get("matcher") == f"^{plugin}:":
                    group["matcher"] = f"^({'|'.join(sorted(p.stem for p in (folder / 'agents').glob('*.md')))})$"
                events.setdefault(event, []).append(group)
    return {"hooks": events}


def build(out):
    listed = json.loads((REPO / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"]
    if not (REPO / "plugins/skill-guard/hooks/hooks.json").is_file():
        sys.exit("plugins/skill-guard is empty. Run git submodule update --init first.")
    plugins = [p["name"] for p in listed if (REPO / "plugins" / p["name"] / "hooks/hooks.json").is_file()]
    for plugin in plugins:
        copy_plugin(plugin, out, plugins)
    (out / "settings.json").write_text(json.dumps(hook_settings(plugins), indent=2) + "\n", encoding="utf-8")


def files(folder):
    return {p.relative_to(folder) for name in BUILT for p in [folder / name, *(folder / name).rglob("*")]
            if p.is_file() and "__pycache__" not in p.parts}


def main():
    with tempfile.TemporaryDirectory() as temp:
        new = pathlib.Path(temp)
        build(new)
        if "--check" in sys.argv[1:]:
            wrong = sorted(str(f) for f in files(new) | files(OUT)
                           if not ((new / f).is_file() and (OUT / f).is_file() and filecmp.cmp(new / f, OUT / f, shallow=False)))
            if wrong:
                sys.exit("dot-claude is out of date. Run python3 tools/build_dot_claude.py\n" + "\n".join("- " + w for w in wrong))
            return
        OUT.mkdir(exist_ok=True)
        for name in BUILT:
            old = OUT / name
            shutil.rmtree(old) if old.is_dir() else old.unlink(missing_ok=True)
            if (new / name).exists():
                shutil.move(new / name, old)


if __name__ == "__main__":
    main()
