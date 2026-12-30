#!/usr/bin/env python3
"""Run the same checks by hand, in CI or in pre-commit: python check.py [paths...]. Exits 1 on any finding."""
import concurrent.futures
import os
import pathlib
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scan  # noqa: E402


def main():
    root = pathlib.Path.cwd()
    scan.CONFIG.update(scan.read_policy(root))
    files = []
    for given in map(pathlib.Path, sys.argv[1:] or ["."]):
        files += [given] if given.is_file() else [p for p in given.rglob("*") if p.is_file()]
    named = [(p, scan.relative(p, root) or str(p)) for p in files if scan.is_python(p)]
    named = [(p, n) for p, n in named if not scan.excluded(n)]
    with concurrent.futures.ThreadPoolExecutor() as pool:
        results = list(pool.map(lambda x: scan.scan(x[0].read_text(encoding="utf-8", errors="replace"), x[1], finish=True), named))
    total = 0
    for (_, name), findings in zip(named, results):
        if findings:
            total += len(findings)
            print(scan.report(name, findings, limit=1000))
    print(f"{total} finding(s) in {len(named)} file(s)")
    sys.exit(bool(total))


if __name__ == "__main__":
    main()
