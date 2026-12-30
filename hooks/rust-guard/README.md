# rust-guard

Claude Code hooks that hold an agent to secure, readable Rust. Every check is a compiler lint, a pattern or a registry lookup. No model is called.

## Install

    claude plugin install rust-guard --marketplace htank898/context-engineering-tools

Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook. To try the plugin from a local copy: `claude --plugin-dir ./hooks/rust-guard`

It needs `python3` (3.9 or later) and clippy. Known-vulnerability checks also need `cargo install cargo-deny@0.22.3 --locked`. The dependency waiting period is enforced by Cargo from Rust 1.100. On older versions it is checked at the end of the turn, after a build may already have run.

## What runs when

| Hook | What it does |
| --- | --- |
| SessionStart | Records the state of the tree, and exports a 7-day waiting period for new dependency versions. |
| PreToolUse on Write and Edit | Refuses the edit when it adds a banned pattern, a lint suppression, an unknown crate, or a change to the rule files. |
| PreToolUse on Bash | Refuses commands that get around the checks, and unknown crates in `cargo add`. Runs the full check before `git commit` and `git push`. |
| Stop | Runs rustfmt, clippy, the patterns and cargo-deny. Claude keeps working until the findings are gone. |

Only lines changed in the session are judged, so existing code does not block anything. If the same findings survive three tries, the hook lets Claude stop and shows them to you.

## Project settings

Put `.claude/rust-guard.json` in the project. Only a person can edit it, and changes apply from the next session.

    {
      "strict": false,
      "unsafe_paths": ["src/ffi/*"],
      "allow": { "clippy::indexing_slicing": ["src/tables.rs"] },
      "allow_crates": ["my-new-crate"],
      "min_publish_age_days": 7,
      "min_downloads": 10000
    }

`strict` adds the lints in the `strict` list of `config/lints.json`, such as `arithmetic_side_effects`. A project's own `clippy.toml` is merged with the bundled one, and its `deny.toml` is used instead of the bundled one.

## Limits

- If an edit or command check crashes or times out, the action is refused (Claude Code 2.1.295 or later). Without `python3`, that means every edit and shell command. On older versions the action goes through.
- A shell command can write a file without passing the edit check. The Stop check still reads the result.
- Blocking rule-file edits made through Bash is a best effort. The policy file is read as it was at the start of the session, so changing it has no effect until the next one. `clippy.toml` and `deny.toml` are read live.
- Patterns see one expression at a time. SQL that is built in one function and run in another can get through.
- Code behind a Cargo feature that is off by default is not compiled, so clippy does not see it.

## Tests

    python3 tests/test_textrules.py
    python3 tests/test_hooks.py    # needs cargo, clippy, cargo-deny and network access
