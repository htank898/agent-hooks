# context-engineering-tools

Tools that give agents better context and hold them to rules they would not reliably follow on their own. Each one is a Claude Code plugin.

## Hooks

The coding and file plugins use linters, patterns, path rules and registry lookups, and call no model. The citation plugin uses fixed rules, plus a small model to judge whether a source is primary and an edited quote is faithful.

| Plugin | For |
| --- | --- |
| [rust-guard](plugins/rust-guard/README.md) | Rust |
| [python-guard](plugins/python-guard/README.md) | Python |
| [citation-guard](plugins/citation-guard/README.md) | Research and essays in verified direct quotes |
| [file-guard](plugins/file-guard/README.md) | Keeping files in a folder layout you choose: ACE, PARA, Johnny Decimal, Zettelkasten, data science or your own |

## Command line tools

This one comes with a skill, and also runs without Claude Code's plugin system.

| Plugin | For |
| --- | --- |
| [recursive-research](plugins/recursive-research/README.md) | Making any folder readable by agents, with a README at every level |

## Install

    /plugin marketplace add htank898/context-engineering-tools
    /plugin install rust-guard@context-engineering-tools
    /plugin install python-guard@context-engineering-tools
    /plugin install citation-guard@context-engineering-tools
    /plugin install file-guard@context-engineering-tools
    /plugin install recursive-research@context-engineering-tools
