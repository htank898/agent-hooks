# auto-lint

Claude Code hooks that run a project's own formatters and linters every time Claude finishes, so nobody has to remember to. No model is called.

## Install

    claude plugin install auto-lint --marketplace htank898/context-engineering-tools

Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook. To try the plugin from a local copy: `claude --plugin-dir ./hooks/auto-lint`

It needs `python3` (3.9 or later), git, and the linters themselves. It never installs one. If one is missing, it says so once and carries on.

## What it runs

| Language | Tools |
| --- | --- |
| JavaScript, TypeScript | ESLint, Biome, oxlint, Prettier and tsc, whichever the project is set up for. With none set up, oxlint if it is installed. |
| Go | gofmt, and golangci-lint 2 or else `go vet` |
| Python | Ruff or Flake8. Black or Ruff's formatter, and mypy, if the project is set up for them. |
| Rust | rustfmt and clippy |
| Ruby | RuboCop. Without a `.rubocop.yml`, only its Lint rules. |
| PHP | PHPStan, Pint and PHP-CS-Fixer if set up. Otherwise a syntax check. |
| Shell | ShellCheck, and shfmt if there is an `.editorconfig` |
| C, C++ | clang-format and clang-tidy, if set up |

Programs in `node_modules/.bin`, `vendor/bin` and `.venv/bin` are used before those on the PATH.

## What happens when Claude finishes

1. Changed files are formatted and safe fixes are applied. A file that did not follow the formatter before is left as it is, so a small edit does not become a large diff.
2. The linters run. Problems that were not there when the session began go back to Claude, which keeps working until they are gone. That includes breakage in files that were not edited.
3. If the same problems survive three tries, Claude stops and they are shown to you.

If nothing changed, nothing runs. This happens at the end of each turn and not when the session closes, because by then Claude can no longer fix anything.

## Project settings

Put `.claude/auto-lint.json` in the project. Changes apply from the next session. `off` takes languages and tools. `languages` adds a language, or replaces a bundled one, in the format of `config/languages.json`.

    {
      "off": ["mypy", "ruby"],
      "languages": {
        "lua": {
          "extensions": [".lua"],
          "tools": [
            { "name": "stylua", "config": ["stylua.toml"], "fix": ["stylua", "{files}"] },
            { "name": "luacheck", "lint": ["luacheck", "--formatter", "plain", "{files}"] }
          ]
        }
      }
    }

A linter has to print `path:line: message` or `path:line:column: message`.

## With rust-guard and python-guard

Those enforce security rules and this keeps code tidy, so they work together. rust-guard already runs rustfmt and clippy. Where it is installed, add `"off": ["rust"]` here so that clippy does not run twice.

## Limits

- Linters run code from the project, such as `eslint.config.js` and `build.rs`. Use this only in projects you trust.
- It does nothing outside a git repository.
- To tell old problems from new ones, it keeps a copy of the project as it was at the start in the plugin's data folder. A copy older than a day is removed when a session starts. In a very large repository the first check is slower.
- Checks stop after nine minutes. Any that did not finish are reported to you and do not block.

## Tests

    python3 tests/test_hooks.py    # skips languages whose tools are not installed
