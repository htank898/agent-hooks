# agent-hooks

Claude Code hooks that hold agents to rules they would not reliably follow on their own. By Harrison ([@htank898](https://github.com/htank898)).

The coding plugins use linters, patterns and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a source is primary.

| Plugin | For |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Rust |
| [python-guard](plugins/python-guard/README.md) | Python |
| [citation-guard](plugins/citation-guard/README.md) | Research and essays with verified citations |

## Install

    /plugin marketplace add htank898/agent-hooks
    /plugin install rust-guard@agent-hooks
    /plugin install python-guard@agent-hooks
    /plugin install citation-guard@agent-hooks
