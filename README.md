# context-engineering-tools

Claude Code hooks, plugins and skills for context engineering. They stop an agent from inventing citations, writing insecure Python or Rust, using a skill that changed after you approved it, or putting files in the wrong place, they make folders of documents readable by agents, and they remind an agent of what it has learned about you.

## Hooks

The coding, file and document plugins use linters, patterns, path rules, converters and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a quote is faithful.

| Hook | For |
| --- | --- |
| [rust-guard](hooks/rust-guard/README.md) | Holding an agent to secure, readable Rust, with Clippy lints, banned patterns and crate lookups |
| [python-guard](hooks/python-guard/README.md) | Blocking insecure Python before it is written, with Ruff, syntax tree rules and PyPI lookups |
| [auto-lint](hooks/auto-lint/README.md) | Running formatters and linters whenever Claude finishes: JavaScript, TypeScript, Go, Python, Rust, Ruby, PHP, shell and C/C++ |
| [citation-guard](hooks/citation-guard/README.md) | Stopping a research agent from inventing citations: every claim is a direct quote, checked against the source |
| [file-guard](hooks/file-guard/README.md) | Keeping an agent's files in a folder layout you choose: ACE, PARA, Johnny Decimal, Zettelkasten, data science or your own |
| [dot-context](hooks/dot-context/README.md) | Keeping a Markdown copy of every Word, Excel, PowerPoint and PDF file in a `.context` folder, current, structured correctly and in Google's Open Knowledge Format |
| [skill-guard](https://github.com/htank898/skill-guard) | Blocking a skill whose files changed after you approved it |
| [agent-memory](hooks/agent-memory/README.md) | Keeping an agent reminded of its memories and thoughts about you and the project, stored privately in `.context` |

## A README in every folder

[recursive-research](https://github.com/htank898/recursive-research), in its own repository, writes a README at every level of a folder, so that agents can find their way in it. It reads Word files, PDFs and similar through the copies that dot-context makes.

## Benchmark

[contextbench](https://github.com/htank898/contextbench), in its own repository, tells you whether your context engineering is working. It runs the same prompts against two sets of context, or the same tasks in two whole setups, such as a project with and without its hooks, and compares quality, tokens, cost and time. It is a command with a local web app, not a plugin:

    uv tool install "contextbench[convert] @ git+https://github.com/htank898/contextbench"
    contextbench ui

## Install

Each folder in [`hooks`](hooks) is one hook, with all its scripts inside. Use it as a plain hook or as a plugin, not both, or it runs twice.

### As plain hooks

1. Copy [`settings.json`](settings.json) into your project's `.claude` folder. If you already have one there, add the entries under `"hooks"` to it.
2. Drag the hooks you want from `hooks` into `.claude/hooks`.
3. If a hook has a `skills` or `agents` folder inside, copy what is in it to `.claude/skills` or `.claude/agents`. Claude Code only looks for them there.

`settings.json` lists every hook and skips the ones whose folder is not there. After the first time, dragging in a folder turns a hook on, and deleting the folder turns it off. Start a new session afterwards, and check with `/hooks`.

To take all of them, from a clone of this repo and into a project without a `.claude` folder:

    mkdir -p PROJECT/.claude/skills PROJECT/.claude/agents
    cp -R hooks settings.json PROJECT/.claude/
    cp -R hooks/*/skills/* PROJECT/.claude/skills/
    cp -R hooks/*/agents/* PROJECT/.claude/agents/

What differs from the plugins:

- No plugin name goes in front: `/file-layout` instead of `/file-guard:file-layout`, `cited-researcher` instead of `citation-guard:cited-researcher`, and `/approve` instead of `/skill-guard:approve`.
- To update a hook, replace its folder.
- The scripts are inside your project, where an agent that is allowed to edit files can change them. A plugin's scripts are stored outside it.
- The commands in `settings.json` need `sh`. On Windows that means Git Bash.

### As plugins

    claude plugin install rust-guard --marketplace htank898/context-engineering-tools
    claude plugin install python-guard --marketplace htank898/context-engineering-tools
    claude plugin install auto-lint --marketplace htank898/context-engineering-tools
    claude plugin install citation-guard --marketplace htank898/context-engineering-tools
    claude plugin install file-guard --marketplace htank898/context-engineering-tools
    claude plugin install skill-guard --marketplace htank898/skill-guard
    claude plugin install dot-context --marketplace htank898/context-engineering-tools
    claude plugin install agent-memory --marketplace htank898/context-engineering-tools

Run these in a terminal. They need Claude Code 2.1.292 or later. If you added this marketplace before and a newer plugin is "not found", run `claude plugin marketplace update context-engineering-tools` first.

## Changing a hook

A hook's folder is also its plugin. The events it runs on are in its `.claude-plugin/plugin.json`. After changing those, run `python3 tools/build_settings.py`. Tests are in `tests`.

skill-guard is developed in [its own repo](https://github.com/htank898/skill-guard), and `hooks/skill-guard` is a copy of the folder there.
