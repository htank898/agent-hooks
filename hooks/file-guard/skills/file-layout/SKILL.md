---
name: file-layout
description: Choose or change the folder layout that file-guard enforces in this workspace (ACE, PARA, Johnny Decimal, Zettelkasten, data science, or the person's own), or tidy existing files into it. Use when asked to set up, switch or enforce how files and folders are organized.
argument-hint: "[layout]"
---

# File layout

If a path below still says CLAUDE_PLUGIN_ROOT, this is not installed as a plugin. Use `.claude/hooks/file-guard` in the project instead.

The hooks do the enforcing. This skill only sets them up.

## Choose a layout

1. If the person has not named one, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check.py" --list`, look at what is already in the workspace, recommend one and let them choose.
2. Preview it with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check.py" . --layout NAME`. This changes nothing. Tell them how many existing items fall outside it.
3. Write `.claude/file-guard.json`. The person is asked to approve it. It takes effect at once.

       { "layout": "ace" }

   Optional settings:
   - `"root": "vault"` when the layout covers only a subfolder.
   - `"rename": { "Simmering": "Heating up" }` for the person's own folder names.
   - `"also": ["Inbox", "Home.md"]` for extra files or folders at the top level.
   - `"ignore": ["*.canvas", "Exports/*"]` for names or paths to leave alone anywhere.

4. Create the top folders only if they want them made now.

For a layout of their own, `"layout"` is an object instead of a name. Copy the shape of a file in `${CLAUDE_PLUGIN_ROOT}/layouts/`.

## Tidy up existing files

Only when asked. Run `check.py`, propose where each item goes, and move files once the person agrees. Update links to anything you move.
