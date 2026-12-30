#!/usr/bin/env python3
"""Write settings.json from the hooks each folder in hooks/ declares in its .claude-plugin/plugin.json.

    python3 tools/build_settings.py           write it
    python3 tools/build_settings.py --check   exit with 1 if it is out of date

With a path, it does the same for the hooks/ folder there."""
import json
import pathlib
import sys

ROOT = "${CLAUDE_PLUGIN_ROOT}"


def command(name, handler):
    """The hook as a command that does nothing while its folder is not there, so settings.json can list every hook."""
    script, *args = handler["args"]
    if handler["command"] != "python3" or not script.startswith(ROOT + "/"):
        sys.exit(f"{name}: don't know how to run {handler}")
    folder = f"$CLAUDE_PROJECT_DIR/.claude/hooks/{name}"
    words = ["exec", "python3", "-B", f'"{folder}{script.removeprefix(ROOT)}"', *args]
    return {**{k: v for k, v in handler.items() if k != "args"}, "command": f'[ ! -d "{folder}" ] || {" ".join(words)}'}


def settings(repo):
    events = {}
    for manifest in sorted((repo / "hooks").glob("*/.claude-plugin/plugin.json")):
        name = manifest.parent.parent.name
        for event, groups in json.loads(manifest.read_text(encoding="utf-8"))["hooks"].items():
            events.setdefault(event, []).extend({**g, "hooks": [command(name, h) for h in g["hooks"]]} for g in groups)
    return json.dumps({"hooks": events}, indent=2) + "\n"


def main():
    given = [a for a in sys.argv[1:] if a != "--check"]
    repo = pathlib.Path(given[0]) if given else pathlib.Path(__file__).resolve().parent.parent
    path, new = repo / "settings.json", settings(repo)
    if "--check" not in sys.argv:
        path.write_text(new, encoding="utf-8")
    elif not path.is_file() or path.read_text(encoding="utf-8") != new:
        sys.exit("settings.json is out of date. Run python3 tools/build_settings.py")


if __name__ == "__main__":
    main()
