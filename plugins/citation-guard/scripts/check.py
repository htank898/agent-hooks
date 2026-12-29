#!/usr/bin/env python3
"""Run all three checks on a file by hand, in CI or in a git hook.

    python3 check.py essay.md
    python3 check.py --verbatim answer.md
    python3 check.py --footnoted report.md
    some-command | python3 check.py -"""
import os
import sys

import citelib as c
import claim_hook
import judge_hook
import quote_hook

args = [a for a in sys.argv[1:] if a not in ("--verbatim", "--footnoted")]
if not args:
    sys.exit(__doc__)
mode, cfg, failed = "verbatim" if "--verbatim" in sys.argv else "footnoted" if "--footnoted" in sys.argv else "essay", c.load_config(), False
mode = c.allowed(mode, cfg)
for name in args:
    text = sys.stdin.read() if name == "-" else open(name, encoding="utf-8").read()
    for hook in (claim_hook, quote_hook, judge_hook):
        problems, notes = hook.check(text, os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), cfg, mode)
        for line in problems:
            failed = True
            print(f"{name}: {line}")
        for line in notes:
            print(line)
print("BLOCKED" if failed else "PASSED")
sys.exit(failed)
