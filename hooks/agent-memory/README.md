# agent-memory

Claude Code hooks and a skill that keep an agent reminded of what it has learned about you and your project.

- A **memory** is concrete: something you said or confirmed that will matter again.
- A **thought** is a hunch, such as a habit the agent may be noticing. It is kept apart until you confirm it or it keeps coming up.

Both are plain Markdown in `.context/memories`, one file per memory and a list in `thoughts.md`. You can read, change or delete them. The hooks call no model.

## Install

    claude plugin install agent-memory --marketplace htank898/context-engineering-tools

To try it from a local copy: `claude --plugin-dir ./hooks/agent-memory`

Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook, and copy `skills/agent-memory` from it to `.claude/skills`. It needs `python3` 3.9 or later and no packages, and works from the first message.

To turn it off, delete those two folders, or run `claude plugin disable agent-memory`. No other plugin here depends on it, and your notes stay.

## What the hooks do

| When | What happens |
| --- | --- |
| You send the first message of a session (`UserPromptSubmit`) | The agent gets one line per memory and all the thoughts, and is asked to review the thoughts once your message is dealt with |
| You send any other message (`UserPromptSubmit`) | It gets a reminder of about 80 tokens: where the notes are, and what goes in them |
| The agent finishes (`Stop`) | If nothing was noted for five messages, it is asked once whether something should be |
| The conversation is about to be summarized (`PreCompact`) | The summary is told to list what was not noted yet. With your next message, the agent gets the full list again and saves those |

The Stop question costs a short extra reply, so it is not asked every time. Set `AGENT_MEMORY_EVERY` to another number of messages, or to `0` to never ask.

The skill holds the format and the rules. It is written so that agents other than Claude Code can follow it too, but they get no reminders.

## Who decides what is remembered

The agent saves without asking, and tells you in one line what it saved. A thought becomes a memory when you confirm it or it was seen on three different days, and is deleted when it turns out wrong or was not seen for 30 days. These are instructions to the agent, not something the hooks check.

Claude Code may ask before each note is written. To allow it in one project, add this to `.claude/settings.local.json`:

    { "permissions": { "allow": ["Edit(/.context/memories/**)"] } }

## Keeping it private

- The folder gets its own `.gitignore` that covers everything in it, so `git add` skips it, whatever the project's own rules say.
- If git tracks the notes anyway, for example after `git add -f`, the hooks stay off for that session and tell you how to undo it.
- In a folder synced by OneDrive, SharePoint, iCloud Drive, Dropbox or Google Drive, the notes are kept in `~/.agent-memory` instead. Desktop and Documents folders that iCloud syncs are not recognized.
- The agent is told never to note secrets, or health, money and family matters unless you ask. No hook checks that.
- What is noted is sent to the model, like anything else the agent reads.

## Limits

- A hook can remind an agent, not make it write something down.
- Notes are per project, and stay on this computer. Git worktrees share those of the main checkout. A fresh clone starts empty.
- Before a summary is made, the agent can't act, only the summary can be steered. What the summary misses is lost.

## Tests

    python -m pytest ../../tests/agent-memory
