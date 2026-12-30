# guard

A Claude Code hook that keeps a hash of every file in your project. Skills, and any folders and files you choose, are blocked until you approve them, and again when they change. For everything else, you are told what changed. No model is called.

## Install

It comes with [context-engine](../../README.md), and also loads by itself with `claude --plugin-dir context-engine/parts/guard`.

It needs `python3` 3.9 or later and no packages. Blocking when the hook itself crashes needs Claude Code 2.1.295 or later.

**Every skill you already have is blocked at first.** Look through them, then type `/guard:guard all approve` once.

## What needs approval

| | Needs approval | What happens when it is new or changed |
| --- | --- | --- |
| Skills, commands and plugins | yes, unless you turn it off | Blocked before it loads, with a list of the files that changed |
| Folders and files you put on guard | yes | Claude can't read, search or edit it with its file tools |
| Every other file | no | You are told when Claude finishes, or at your next message |

## Commands

| Type | To |
| --- | --- |
| `/guard:guard docs` | put a folder or file on guard as it is now. If it is on guard already, see what needs approval |
| `/guard:guard docs approve` | approve what is in it now, and put it on guard if it wasn't |
| `/guard:guard docs deny` | block all of it, changed or not, until you approve it |
| `/guard:unguard docs` | take it off guard, or take back a deny |
| `/guard:guard deploy approve` | approve a skill. `deny` and `unguard` work for skills too, and an unguarded skill runs without approval |
| `/guard:guard all approve` | approve everything here as it is now, except what you denied |
| `/guard:guard` | list what is on guard, approved, changed or denied |

As part of context-engine they are `/context-engine:guard` and `/context-engine:unguard`, and in a project made from its template just `/guard` and `/unguard`. `/approve deploy` and `/approve all` still work.

- A folder on guard covers every file in it, also new ones. Files are approved one by one, so one changed file does not block the others. If Claude changes a file, that needs approval too.
- Folders such as `node_modules` and `.git` are left out, unless you put them on guard themselves. In context-engine, so is `.context`.
- A Markdown copy in `.context` follows its original: if `docs/plan.docx` is denied or needs approval, so does its copy. The pages about a denied folder are blocked too.
- Quotes are optional. If a skill and a folder have the same name, the name means the skill and `docs/` the folder.
- Only folders and files inside the project can be put on guard.

The hook answers these itself, so the reply appears after "Operation stopped by hook". Claude can't use these commands, and you are asked before it runs a shell command that uses one or changes guard's settings.

## What you are told

- **When Claude finishes**, you see which files were added, changed or removed during the turn, also through shell commands. Claude does not see this and does not go on because of it.
- **At your next message**, you and Claude see what changed since Claude finished. If you interrupted Claude, or an error ended its turn, that includes the changes from that turn.
- **If a check takes more than 20 seconds**, you are told that it is incomplete. What changed is told once a check finishes.

Nothing is said when nothing changed. At most 10 files are named, with the number of the rest.

## Settings

Yours are in `~/.claude/guard.json` and count in every project. All of them are optional:

    {
      "skills": true,
      "files": ["AGENTS.md", ".env*", "infra/"],
      "ignore": ["data"],
      "report": true
    }

- `skills`: `false` lets every skill run without approval.
- `files`: files that are always on guard, for patterns that a command can't express or to share them with a project. Without a slash it is a file name in any folder. With one it is a path from the project folder, and ending in a slash means everything in that folder. `*` stands for anything, slashes included. If Claude changes such a file, it needs approval again.
- `ignore`: names of folders or files to leave out of the record.
- `report`: `false` keeps the record without telling you what changed.

A project can add to `files` and `ignore` in its own `.claude/guard.json`. It can't turn off approval of skills or take anything off guard, because then a repository you clone could.

## The record

Other tools can use the record to find out what changed without looking through the project again. guard brings it up to date when a session starts, at each message you send and when Claude finishes. There is one file per project:

    ~/.claude/guard/projects/<key>.json

The key is the first 16 hex digits of the SHA-256 of the project's real absolute path. If `CLAUDE_CONFIG_DIR` is set, it is used instead of `~/.claude`.

    {
      "version": 1,
      "project": "/Users/me/project",
      "id": "5f0c...",
      "updated": 1798660227.1,
      "revision": 12,
      "files": {"docs/a.md": {"hash": "9f86...", "revision": 9, "added": 3}},
      "removed": {"docs/b.md": 11}
    }

`revision` goes up by one whenever a check finds changes. A file's `revision` is when its content last changed, `added` is when it appeared, and `removed` says when a file went away. To follow changes, remember `id` and `revision`, and later take everything with a higher one. If `id` is different, the record was started over, so check everything. `updated` is the time of the last finished check, and is 0 until there is one.

A `hash` is a SHA-256, or other text for links, files over 100 MB and files that are only online, so only compare it. Ignore keys that are not listed here, and don't write to the file.

It leaves out `.git`, `__pycache__`, `node_modules`, `.venv`, `venv`, `.DS_Store` and `.claude/worktrees`. Nothing is recorded when the project is your home folder. In a test with 50,000 small files, the first check took about a second and later ones half a second. A check stops after 20 seconds and goes on the next time.

## Limits

- It tells you that something changed, not whether it is safe. Look before you approve.
- A folder on guard suits things that rarely change. In one that Claude or recursive-research writes to, each change needs your approval before Claude can open that file again.
- Claude can still search from a folder above one that is on guard or denied, and see lines from it. The same goes for a search of all of `.context`.
- The index page of a folder in `.context` shows how each document in it starts, or a description of it. It stays readable when only some files in that folder are denied or changed. Other pages there that sum up several folders can mention them too.
- An agent with a shell can get around any hook. A listed file can still be read with a shell command, or turn up in a search of its folder.
- Claude Code loads `CLAUDE.md` itself, so listing it does not keep it out. You are told that it changed.
- On Windows, a change that keeps a file's size and time is not told. A skill or a file on guard is still blocked after one.
- "Changed during this turn" does not say by whom. It can be Claude, you, a sync app, another session or a hook. Two sessions in one project share the record, so one can be told of changes made in the other.
- A file that is changed and put back before the check is not told.
- Skills built into Claude Code have no files to check, so they always work. Plugins loaded with `--plugin-dir`, skills from `--add-dir` folders outside the project, and skills preloaded into a subagent are not checked.
- A plugin folder inside `.claude/skills` is checked like any plugin, but Claude Code starts its hooks before guard can block anything.
- A plugin is approved whole, so updating it means approving it again. So does a skill that saves files in its own folder.
- Approvals are kept on your computer. A new cloud session starts with none.
