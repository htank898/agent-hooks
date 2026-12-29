#!/usr/bin/env python3
"""The same checks by hand or in CI.

  check.py [FOLDER]                  list everything outside the folder's layout; exits 1 if there is any
  check.py [FOLDER] --layout NAME    try a layout without choosing it
  check.py --list                    show the layouts that come with the plugin"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", nargs="?", default=".")
    parser.add_argument("--layout", choices=layout.names())
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name in layout.names():
            print(f"[{name}]\n{layout.Layout('.', {'layout': name}).outline()}\n")
        return
    try:
        chosen = layout.Layout(args.folder, {"layout": args.layout}) if args.layout else layout.load(args.folder)
    except layout.BadSettings as e:
        sys.exit(str(e))
    if chosen is None:
        sys.exit(f"{args.folder} has no {layout.SETTINGS}. Use --layout to try one of: {', '.join(layout.names())}")
    problems = chosen.scan()
    for text in problems.values():
        print("- " + text)
    print(f"{len(problems)} item(s) outside the {chosen.title} layout")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
