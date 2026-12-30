# context-engineering-tools

Claude Code hooks, plugins and skills for context engineering. They stop an agent from inventing citations, writing insecure Python or Rust, using a skill that changed after you approved it, or putting files in the wrong place, they make folders of documents readable by agents, and they remind an agent of what it has learned about you.

## Hooks

The coding and file plugins use linters, patterns, path rules and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a quote is faithful.

| Plugin | For |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Holding an agent to secure, readable Rust, with Clippy lints, banned patterns and crate lookups |
| [python-guard](plugins/python-guard/README.md) | Blocking insecure Python before it is written, with Ruff, syntax tree rules and PyPI lookups |
| [auto-lint](plugins/auto-lint/README.md) | Running formatters and linters whenever Claude finishes: JavaScript, TypeScript, Go, Python, Rust, Ruby, PHP, shell and C/C++ |
| [citation-guard](plugins/citation-guard/README.md) | Stopping a research agent from inventing citations: every claim is a direct quote, checked against the source |
| [file-guard](plugins/file-guard/README.md) | Keeping an agent's files in a folder layout you choose: ACE, PARA, Johnny Decimal, Zettelkasten, data science or your own |
| [skill-guard](plugins/skill-guard/README.md) | Blocking a skill whose files changed after you approved it |
| [agent-memory](plugins/agent-memory/README.md) | Keeping an agent reminded of its memories and thoughts about you and the project, stored privately in `.context` |

## Command line tools

This one comes with two skills, and also runs without Claude Code's plugin system.

| Plugin | For |
| --- | --- |
| [recursive-research](plugins/recursive-research/README.md) | Making any folder readable by agents, with a README at every level or an always current `.context` folder in Google's Open Knowledge Format |

## Benchmark

[contextbench](https://github.com/htank898/contextbench), in its own repository, tells you whether your context engineering is working. It runs the same prompts against two sets of context, or the same tasks in two whole setups, such as a project with and without its hooks, and compares quality, tokens, cost and time. It is a command with a local web app, not a plugin:

    uv tool install "contextbench[convert] @ git+https://github.com/htank898/contextbench"
    contextbench ui

## Install

As hooks in your own project, with nothing to install: drag them from [dot-claude](dot-claude/README.md) into your `.claude` folder. Its `settings.json` is already set up for all of them.

As plugins:

    claude plugin install rust-guard --marketplace htank898/context-engineering-tools
    claude plugin install python-guard --marketplace htank898/context-engineering-tools
    claude plugin install auto-lint --marketplace htank898/context-engineering-tools
    claude plugin install citation-guard --marketplace htank898/context-engineering-tools
    claude plugin install file-guard --marketplace htank898/context-engineering-tools
    claude plugin install skill-guard --marketplace htank898/context-engineering-tools
    claude plugin install recursive-research --marketplace htank898/context-engineering-tools
    claude plugin install agent-memory --marketplace htank898/context-engineering-tools

Run these in a terminal. They need Claude Code 2.1.292 or later. If you added this marketplace before and a newer plugin is "not found", run `claude plugin marketplace update context-engineering-tools` first.
