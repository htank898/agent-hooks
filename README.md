# context-engineering-tools

Claude Code plugins for context engineering. The main one, [context-engine](context-engine/README.md), keeps a project's context current and readable for agents. The others stop an agent from writing insecure Python or Rust, leaving lint errors behind, or inventing citations.

## context-engine

    claude plugin install context-engine --marketplace htank898/context-engineering-tools

One install, with four parts that work together whenever something changes: [guard](context-engine/parts/guard/README.md) records what changed and blocks skills you have not approved, [open-knowledge](context-engine/parts/open-knowledge/README.md) copies documents into Markdown, [recursive-research](context-engine/parts/recursive-research/README.md) describes every folder, and [agent-memory](context-engine/parts/agent-memory/README.md) reminds the agent of what it has learned. [Read more](context-engine/README.md)

The [template](template/README.md) is the same as a `.claude` folder, to start a project from or to copy into one, with nothing to install.

## Hooks

The coding plugins use linters, patterns and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a quote is faithful.

| Hook | For |
| --- | --- |
| [rust-guard](hooks/rust-guard/README.md) | Holding an agent to secure, readable Rust, with Clippy lints, banned patterns and crate lookups |
| [python-guard](hooks/python-guard/README.md) | Blocking insecure Python before it is written, with Ruff, syntax tree rules and PyPI lookups |
| [auto-lint](hooks/auto-lint/README.md) | Running formatters and linters whenever Claude finishes: JavaScript, TypeScript, Go, Python, Rust, Ruby, PHP, shell and C/C++ |
| [citation-guard](hooks/citation-guard/README.md) | Stopping a research agent from inventing citations: every claim is a direct quote, checked against the source |

## Benchmark

[contextbench](https://github.com/htank898/contextbench), in its own repository, tells you whether your context engineering is working. It runs the same prompts against two sets of context, or the same tasks in two whole setups, such as a project with and without its hooks, and compares quality, tokens, cost and time. It is a command with a local web app, not a plugin:

    uv tool install "contextbench[convert] @ git+https://github.com/htank898/contextbench"
    contextbench ui

## Install

Each folder in [`hooks`](hooks) is one hook, with all its scripts inside. Use it as a plain hook or as a plugin, not both, or it runs twice.

### As plain hooks

1. Copy [`settings.json`](settings.json) into your project's `.claude` folder. If you already have one there, add the entries under `"hooks"` to it.
2. Drag the hooks you want from `hooks` into `.claude/hooks`.
3. citation-guard has an `agents` folder inside. Copy what is in it to `.claude/agents`, because Claude Code only looks there.

`settings.json` lists every hook and skips the ones whose folder is not there. After the first time, dragging in a folder turns a hook on, and deleting the folder turns it off. Start a new session afterwards, and check with `/hooks`.

To take all of them, from a clone of this repo and into a project without a `.claude` folder:

    mkdir -p PROJECT/.claude/agents
    cp -R hooks settings.json PROJECT/.claude/
    cp -R hooks/*/agents/* PROJECT/.claude/agents/

What differs from the plugins:

- No plugin name goes in front: `cited-researcher` instead of `citation-guard:cited-researcher`.
- To update a hook, replace its folder.
- The scripts are inside your project, where an agent that is allowed to edit files can change them. A plugin's scripts are stored outside it.
- The commands in `settings.json` need `sh`. On Windows that means Git Bash.

### As plugins

    claude plugin install rust-guard --marketplace htank898/context-engineering-tools
    claude plugin install python-guard --marketplace htank898/context-engineering-tools
    claude plugin install auto-lint --marketplace htank898/context-engineering-tools
    claude plugin install citation-guard --marketplace htank898/context-engineering-tools

Run these in a terminal. They need Claude Code 2.1.292 or later. If you added this marketplace before and a newer plugin is "not found", run `claude plugin marketplace update context-engineering-tools` first.

## Changing a hook

A hook's folder is also its plugin. The events it runs on are in its `.claude-plugin/plugin.json`. After changing those, run `python3 tools/build_settings.py`. Tests are in `tests`.
