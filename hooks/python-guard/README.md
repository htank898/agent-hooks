# python-guard

Claude Code hooks that refuse insecure Python before it is written. Every check is a Ruff rule, a rule over Python's own syntax tree, or a PyPI lookup. No model is called.

## Install

    claude plugin install python-guard --marketplace htank898/context-engineering-tools

Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook. To try the plugin from a local copy: `claude --plugin-dir ./hooks/python-guard`

It needs `pip install ruff==0.17.8`, and `python3` 3.11 or later that is at least as new as the syntax your project uses. Blocking an edit when the hook itself crashes needs Claude Code 2.1.295 or later.

## What runs when

| Hook | What it does |
| --- | --- |
| SessionStart | Records the state of the tree and the policy file. |
| PreToolUse on Write, Edit and NotebookEdit | Checks the file as it would look afterwards. A new problem means the edit is refused, with the line and the fix. |
| PreToolUse on Bash | Refuses installs of packages that don't exist, are under 30 days old, or are pinned to a version with a known hole. Refuses unsafe indexes and `curl \| sh`. |
| Stop and SubagentStop | Checks everything changed in the session, including through the shell or in commits, and adds a few tidiness rules. |

Problems that were already there never block an unrelated edit. If the same findings survive three tries, the hook lets Claude stop and shows them to you.

## Project settings

Put `.claude/python-guard.json` in the project. Only a person can edit it, and changes apply from the next session. `# noqa` does not silence a security rule.

    {
      "allow": { "csrf-disabled": ["app/webhooks.py"], "S104": ["docker/*"] },
      "allow_packages": ["my-internal-package"],
      "allow_indexes": ["https://pypi.org/simple"],
      "min_package_age_days": 30
    }

## Outside an agent

    python scripts/check.py src/     # for CI or pre-commit; exits 1 on a finding
    python -m pytest ../../tests/python-guard           # one insecure example per rule, plus safe look-alikes

## Limits

- Request data is followed inside one function only, and a function the check does not know is trusted to validate its input.
- Package names are sent to pypi.org. If it can't be reached, a person is asked.
- Unpinned packages are checked for existence and age, not for known holes.
- An agent with a shell can still get around a hook on purpose. Run `check.py` in CI as the backstop.
