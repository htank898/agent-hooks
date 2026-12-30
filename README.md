# context-engineering-tools

Tools that give agents better context and hold them to rules they would not reliably follow on their own. All but the benchmark are Claude Code plugins.

## Hooks

The coding and file plugins use linters, patterns, path rules and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a quote is faithful.

| Plugin | For |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Rust |
| [python-guard](plugins/python-guard/README.md) | Python |
| [auto-lint](plugins/auto-lint/README.md) | JavaScript, TypeScript, Go, Python, Rust, Ruby, PHP, shell and C/C++, through their own linters |
| [citation-guard](plugins/citation-guard/README.md) | Research and essays in verified direct quotes |
| [file-guard](plugins/file-guard/README.md) | Keeping files in a folder layout you choose: ACE, PARA, Johnny Decimal, Zettelkasten, data science or your own |
| [skill-guard](plugins/skill-guard/README.md) | Blocking a skill whose files changed after you approved it |

## Command line tools

This one comes with two skills, and also runs without Claude Code's plugin system.

| Plugin | For |
| --- | --- |
| [recursive-research](plugins/recursive-research/README.md) | Making any folder readable by agents, with a README at every level or an always current `.context` folder in Google's Open Knowledge Format |

## Benchmark

[contextbench](tools/contextbench/README.md) tells you whether your context engineering is working. It runs the same prompts against two sets of context, or the same tasks in two whole setups, such as a project with and without its hooks, and compares quality, tokens, cost and time. It is a command with a local web app, not a plugin:

    uv tool install "contextbench[convert] @ git+https://github.com/htank898/context-engineering-tools#subdirectory=tools/contextbench"
    contextbench ui

## Install

As hooks in your own project, with nothing to install: drag them from [dot-claude](dot-claude/README.md) into your `.claude` folder. Its `settings.json` is already set up for all of them.

As plugins:

    /plugin marketplace add htank898/context-engineering-tools
    /plugin install rust-guard@context-engineering-tools
    /plugin install python-guard@context-engineering-tools
    /plugin install auto-lint@context-engineering-tools
    /plugin install citation-guard@context-engineering-tools
    /plugin install file-guard@context-engineering-tools
    /plugin install skill-guard@context-engineering-tools
    /plugin install recursive-research@context-engineering-tools
