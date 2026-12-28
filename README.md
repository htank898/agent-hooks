# agent-hooks

Claude Code hooks that hold agents to rules they would not reliably follow on their own.

The coding plugins use linters, patterns and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a source is primary and an edited quote is faithful.

| Plugin | For |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Rust |
| [python-guard](plugins/python-guard/README.md) | Python |
| [citation-guard](plugins/citation-guard/README.md) | Research and essays in verified direct quotes |

One plugin is a command line tool with a skill, not a set of hooks:

| Plugin | For |
| --- | --- |
| [recursive-research](plugins/recursive-research/README.md) | Making any folder readable by agents, with a README at every level |

## Install

    /plugin marketplace add htank898/agent-hooks
    /plugin install rust-guard@agent-hooks
    /plugin install python-guard@agent-hooks
    /plugin install citation-guard@agent-hooks
    /plugin install recursive-research@agent-hooks
