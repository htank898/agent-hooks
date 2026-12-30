# dot-claude

Every hook in this repo as a ready-made `.claude` folder, with no plugin to install. It is named `dot-claude` so that you can see it in Finder, and so that the hooks don't switch themselves on inside this repo.

## Take all of it

If your project has no `.claude` folder yet, copy `dot-claude` into it and rename the copy to `.claude`.

## Take one hook

1. Set up `settings.json` once. Copy it into your project's `.claude` folder. If you already have one there, add the entries under `"hooks"` to it.
2. Drag the hook's folder from `hooks/` into your `.claude/hooks/`. If the table lists something else for it, take that too.

`settings.json` already lists every hook and skips the ones whose folder is not there. Adding a hook later is only dragging in its folder, and deleting the folder turns it off.

| Hook | Also take | Before it does anything |
| --- | --- | --- |
| `hooks/rust-guard` | | Needs clippy ([details](../plugins/rust-guard/README.md)) |
| `hooks/python-guard` | | Needs ruff ([details](../plugins/python-guard/README.md)) |
| `hooks/auto-lint` | | Uses the linters your project already has ([details](../plugins/auto-lint/README.md)) |
| `hooks/citation-guard` | the three files in `agents/` | Checks only those three agents, and needs a `library` folder ([details](../plugins/citation-guard/README.md)) |
| `hooks/file-guard` | `skills/file-layout` | Choose a layout with `/file-layout` ([details](../plugins/file-guard/README.md)) |
| `hooks/skill-guard` | `skills/skill-guard-approve` | Approve your skills with `/skill-guard-approve all` ([details](https://github.com/htank898/skill-guard)) |
| `hooks/recursive-research` | `skills/recursive-research`, `skills/open-knowledge` | Run `/recursive-research` on a folder, or `/open-knowledge` for Google's Open Knowledge Format ([details](../plugins/recursive-research/README.md)) |
| `hooks/agent-memory` | `skills/agent-memory` | Nothing. It keeps private notes in `.context/memories` ([details](../plugins/agent-memory/README.md)) |

Start a new session afterwards, and check with `/hooks` that they are listed.

## Different from the plugins

- Use a hook here or as a plugin, not both, or it runs twice.
- Names are shorter, because no plugin name goes in front: `/file-layout` instead of `/file-guard:file-layout`, `cited-researcher` instead of `citation-guard:cited-researcher`, and `/skill-guard-approve` instead of `/skill-guard:approve`.
- Nothing updates by itself. To update, replace the hook's folder.
- The scripts are inside your project, where an agent that is allowed to edit files can change them. A plugin's scripts are stored outside it. python-guard and auto-lint leave these hook folders out of their checks.
- The commands in `settings.json` need `sh`. On Windows that means Git Bash.

## Changing a hook

Everything here except this file is built from `plugins/`. Change the plugin, then run `python3 tools/build_dot_claude.py`.

skill-guard is developed in [its own repo](https://github.com/htank898/skill-guard) and is a git submodule here. Run `git submodule update --init` once after cloning. To take its latest version, run `git submodule update --remote plugins/skill-guard` before the build.
