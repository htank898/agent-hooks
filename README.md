# agent-hooks

Claude Code hooks that hold a coding agent to secure coding rules. The checks are linters, patterns and registry lookups. No model is called.

| Plugin | Stack |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Rust |
| [python-guard](plugins/python-guard/README.md) | Python |

## Install

    /plugin marketplace add htank898/agent-hooks
    /plugin install rust-guard@agent-hooks
    /plugin install python-guard@agent-hooks
