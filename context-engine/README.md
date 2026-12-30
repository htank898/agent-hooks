# context-engine

One Claude Code plugin that keeps a project's context current and readable for agents. Four parts work together, by themselves, whenever something changes:

| Part | What it does | Calls a model |
| --- | --- | --- |
| [guard](parts/guard/README.md) | Keeps a hash of every file, tells you what changed, and blocks skills until you approve them | no |
| [open-knowledge](parts/open-knowledge/README.md) | Copies every Word, Excel, PowerPoint, PDF and text file into `.context` as Markdown, in Open Knowledge Format | no |
| [recursive-research](parts/recursive-research/README.md) | Describes every folder, from the deepest up, sorts the files by topic, makes a glossary, and redoes only the folders that changed and those above them | yes, Haiku by default |
| [agent-memory](parts/agent-memory/README.md) | Reminds the agent of what it learned about you and the project | no |

Everything an agent needs to read ends up in one place:

    .context/
      index.md               where to start
      docs/quote.docx.md     a copy of each document, in the project's own layout
      recursive-research/    a description of each folder, topics/ and glossary.md
      memories/              the agent's notes, kept out of git

## Install

    claude plugin install context-engine --marketplace htank898/context-engineering-tools

It needs Python 3.10 or later, Claude Code 2.1.295 or later, and macOS or Linux. Then, in a project:

1. Type `/context-engine:approve all` once. guard blocks every skill until you have.
2. To have folders described, ask Claude to run recursive-research on the project once. That sends text from your files to Claude, so it does not start by itself unless you [set it to](#settings). After that it stays up to date.

Or skip the install: the [template](../template/README.md) is a `.claude` folder with all of this in it, to start a project from or to copy into one. If a project has that copy and you also have the plugin, only the plugin runs.

If you have guard, skill-guard, agent-memory or recursive-research installed as separate plugins, uninstall those, or they run twice.

## What happens when

Claude Code starts the hooks of an event all at once. These parts build on each other, so one script, `run.py`, runs them in order and gives one answer.

| When | guard | open-knowledge | recursive-research | agent-memory |
| --- | --- | --- | --- | --- |
| A session starts | updates the record of changes | updates the copies | describes what changed, in the background | |
| You send a message | tells you and Claude what changed since the last turn | | | lists the notes, or reminds of them |
| Claude uses a skill or a file | blocks what you have not approved | sends it to the copy of a document | | |
| Claude finishes | tells you what changed during the turn | updates the copies | describes what changed, in the background | now and then asks if something should be noted |

- If guard refuses something, that is final, whatever the other parts say.
- If guard crashes, the action is blocked. If another part crashes, you are told and the rest goes on.
- guard's record of changes is the one the other parts use. It is in `~/.claude/guard/projects`.

## Settings

All optional, in `~/.claude/context-engine.json` for every project, or `.claude/context-engine.json` for one:

    {
      "off": ["agent-memory"],
      "guard": { "files": ["AGENTS.md"] },
      "open-knowledge": { "only": false },
      "recursive-research": { "model": "haiku", "auto": true, "start": false }
    }

`off` turns parts off. Each part's README has its settings. The project's file wins, except that it can't turn guard off or loosen it, because then a repository you clone could. To leave documents out, use `.contextignore`.

`"only": true` keeps Claude in `.context`: it can no longer read or search a document or text file outside it, and is sent to the copy instead. [How far that goes](parts/open-knowledge/README.md#reading-only-the-context-folder).

`"start": true` also makes the first description of a project start by itself. That sends text from its files to Claude and uses your account, so it is off until you ask for it.

## Limits

- Each use of a file or skill waits about a tenth of a second for the hooks.
- The first session in a project with documents downloads about 250 MB of packages that read them, once per computer.

## Changing it

Each part is a plugin of its own in `parts`, with its events in its `.claude-plugin/plugin.json`. After changing those, run `python3 tools/build_bundle.py`. recursive-research is developed in [its own repository](https://github.com/htank898/recursive-research), and `python3 tools/copy_recursive_research.py` brings a version of it in here. `python3 tools/build_template.py FOLDER` makes the template project.
