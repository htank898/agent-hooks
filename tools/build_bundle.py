#!/usr/bin/env python3
"""Write the hooks and skills in context-engine's plugin.json from what its parts declare.

    python3 tools/build_bundle.py           write it
    python3 tools/build_bundle.py --check   exit with 1 if it is out of date"""
import json
import pathlib
import re
import sys

BUNDLE = pathlib.Path(__file__).resolve().parent.parent / "hooks" / "context-engine"
MANIFEST = BUNDLE / ".claude-plugin" / "plugin.json"


def build():
    sys.path.insert(0, str(BUNDLE))
    import run
    events, skills = {}, []
    for part in run.parts():
        folder = BUNDLE / "parts" / part
        if (folder / "skills").is_dir():
            skills.append(f"./parts/{part}/skills/")
        for event, groups in json.loads((folder / ".claude-plugin/plugin.json").read_text(encoding="utf-8")).get("hooks", {}).items():
            for group in groups:
                for handler in group["hooks"]:
                    if handler["type"] != "command" or "args" not in handler:
                        sys.exit(f"{part}: the runner can't run {handler}")
                    events.setdefault(event, []).append((group.get("matcher"), handler))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["skills"] = skills
    manifest["hooks"] = {event: [combined(found)] for event, found in events.items()}
    return json.dumps(manifest, indent=2) + "\n"


def combined(found):
    # The parts run one after another, so they need the sum of their times.
    handler = {"type": "command", "command": "python3", "args": ["${CLAUDE_PLUGIN_ROOT}/run.py"],
               "timeout": sum(h.get("timeout", 600) for _, h in found if not h.get("async")) + 10}
    if any(h.get("onFailure") == "block" for _, h in found):
        handler["onFailure"] = "block"
    matchers = [m or "" for m, _ in found]
    if all(re.fullmatch(r"[\w\-|]+", m) for m in matchers):
        return {"matcher": "|".join(dict.fromkeys(name for m in matchers for name in m.split("|"))), "hooks": [handler]}
    return {"hooks": [handler]}


if __name__ == "__main__":
    new = build()
    if "--check" not in sys.argv:
        MANIFEST.write_text(new, encoding="utf-8")
    elif MANIFEST.read_text(encoding="utf-8") != new:
        sys.exit("context-engine's plugin.json is out of date. Run python3 tools/build_bundle.py")
