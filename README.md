# context-engineering-tools

Tools that give agents better context and hold them to rules they would not reliably follow on their own. Each one is a Claude Code plugin.

## Hooks

The coding plugins use linters, patterns and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a source is primary and an edited quote is faithful.

| Plugin | For |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Rust |
| [python-guard](plugins/python-guard/README.md) | Python |
| [auto-lint](plugins/auto-lint/README.md) | JavaScript, TypeScript, Go, Python, Rust, Ruby, PHP, shell and C/C++, through their own linters |
| [citation-guard](plugins/citation-guard/README.md) | Research and essays in verified direct quotes |

## Command line tools

This one comes with a skill, and also runs without Claude Code's plugin system.

| Plugin | For |
| --- | --- |
| [recursive-research](plugins/recursive-research/README.md) | Making any folder readable by agents, with a README at every level |

## Install

    /plugin marketplace add htank898/context-engineering-tools
    /plugin install rust-guard@context-engineering-tools
    /plugin install python-guard@context-engineering-tools
    /plugin install auto-lint@context-engineering-tools
    /plugin install citation-guard@context-engineering-tools
    /plugin install recursive-research@context-engineering-tools
