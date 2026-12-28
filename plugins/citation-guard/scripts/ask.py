#!/usr/bin/env python3
"""Quote-only chatbot. Run it in the project that holds your library:

    python3 ask.py "your question"

Checks the finished answer once more and prints it only if it passes."""
import os
import pathlib
import subprocess
import sys

if len(sys.argv) != 2:
    sys.exit(__doc__)
plugin, project = pathlib.Path(__file__).resolve().parent.parent, os.getcwd()
run = subprocess.run(["claude", "-p", "--plugin-dir", str(plugin), "--agent", "citation-guard:quote-only",
                      "--allowedTools", "WebSearch,WebFetch", "--", sys.argv[1]], capture_output=True, text=True)
if run.returncode:
    sys.exit(f"Claude could not answer: {run.stderr.strip() or run.stdout.strip()}")
if not run.stdout.strip():
    sys.exit("No answer passed the citation check, so nothing is shown.")
check = subprocess.run([sys.executable, plugin / "scripts/check.py", "--verbatim", "-"], input=run.stdout,
                       capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": project})
if check.returncode:
    sys.exit("Answer withheld, because it did not pass the citation check:\n" + (check.stdout or check.stderr))
print(run.stdout.strip())
