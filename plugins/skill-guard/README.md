# skill-guard

Claude Code hooks that block a skill when its files have changed since you approved it. You are told which files are different, and the skill stays blocked until you approve it again. Everything is file hashes. No model is called.

## Install

    /plugin marketplace add htank898/context-engineering-tools
    /plugin install skill-guard@context-engineering-tools

To try it from a local copy: `claude --plugin-dir ./plugins/skill-guard`

It needs `python3` 3.9 or later and no packages. Blocking when the hook itself crashes needs Claude Code 2.1.295 or later.

## Approve your skills

| Type | To |
| --- | --- |
| `/skill-guard:approve deploy` | approve one skill as its files are now |
| `/skill-guard:approve all` | approve every skill, command and plugin found here |
| `/skill-guard:approve` | list what is approved, changed or not approved |

The hook answers these itself, so Claude Code shows the answer under "operation blocked by hook". That is expected, and nothing is sent to the model.

Skills you never approved work as before.

When an approved skill changes:

    skill-guard blocked deploy, because it has changed since you approved it.
    - changed: scripts/run.sh
    - added: node_modules/x/index.js
    The files are in ~/.claude/skills/deploy. If you expected this, look at them and then type: /skill-guard:approve deploy

## What it checks

| When | What happens |
| --- | --- |
| Claude uses a skill, or you type its name | Every file in the skill's folder is compared with the ones you approved, before the skill is loaded and before any command inside it runs. |
| A second skill turns up with an approved name | Blocked until you approve that one too. |
| Claude writes to the approvals, or runs this hook by hand | You are asked first. |

It covers personal, project and claude.ai skills, files in `.claude/commands`, and installed plugins. A plugin is approved whole, because its skills can run anything in it, so updating a plugin means approving it again. Links are followed, so a link pointed somewhere else counts as a change.

## Limits

- It tells you that a skill changed, not whether it is safe. Look at a skill before you approve it.
- Claude can still open a skill's files directly, and an agent with a shell can get around any hook.
- A skill preloaded into a subagent through the agent's `skills` list is not checked, because no hook runs for it.
- Files are checked when the skill is used. A script changed after that, in the same session, is caught the next time.
- `__pycache__`, `.git` and `.DS_Store` are ignored. A skill that saves files in its own folder will need approving again.
- Plugins loaded with `--plugin-dir`, and skills from `--add-dir` folders outside the project, are not checked.

## Tests

    python -m pytest tests
