#!/usr/bin/env python3
"""Make the template project: what is in template/, plus context-engine in its .claude folder.

    python3 tools/build_template.py FOLDER

The hooks are plain ones in .claude/settings.json, not a plugin, because Claude Code also runs those in cloud sessions
and in a folder whose parent you trusted. In a folder that has the template already, it only replaces context-engine."""
import json
import pathlib
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
BUNDLE = REPO / "context-engine"
GONE = ("dot-context",)  # skills that an older template has
NOT_NEEDED = shutil.ignore_patterns("__pycache__", "skills", ".claude-plugin", "README.md")


def build(target):
    claude, home = target / ".claude", target / ".claude/hooks/context-engine"
    if not home.exists():
        shutil.copytree(REPO / "template", target, dirs_exist_ok=True)
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    for name in GONE:
        shutil.rmtree(claude / "skills" / name, ignore_errors=True)
    for name in ("run.py", "start.ps1", ".gitattributes"):
        shutil.copy(BUNDLE / name, home)
    for part in sorted((BUNDLE / "parts").iterdir()):
        inside = home / "parts" / part.name
        shutil.copytree(part, inside, ignore=NOT_NEEDED)
        (inside / ".claude-plugin").mkdir()
        shutil.copy(part / ".claude-plugin/plugin.json", inside / ".claude-plugin")  # run.py reads its hooks from there
        for skill in sorted(part.glob("skills/*")):  # Claude Code looks for a project's skills only in .claude/skills
            shutil.rmtree(claude / "skills" / skill.name, ignore_errors=True)
            shutil.copytree(skill, claude / "skills" / skill.name)
            text = claude / "skills" / skill.name / "SKILL.md"
            text.write_text(text.read_text(encoding="utf-8").replace(
                'python3 "${CLAUDE_SKILL_DIR}/../../', f'python3 -B "${{CLAUDE_SKILL_DIR}}/../../hooks/context-engine/parts/{part.name}/'), encoding="utf-8")
    settings = claude / "settings.json"
    given = json.loads(settings.read_text(encoding="utf-8")) if settings.is_file() else {}
    hooks = json.loads((BUNDLE / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["hooks"]
    for groups in hooks.values():
        groups[0]["hooks"][0]["command"] = '. "${CLAUDE_PROJECT_DIR}/.claude/hooks/context-engine/start.ps1"'
    settings.write_text(json.dumps({**given, "hooks": hooks}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(pathlib.Path(sys.argv[1]))
