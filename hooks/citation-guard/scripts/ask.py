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
hook, project = pathlib.Path(__file__).resolve().parent.parent, os.getcwd()
# Dragged into the project, the hooks are already on and the agent has its short name.
plain = pathlib.Path(project, ".claude/agents/quote-only.md").is_file()
agent = ["--agent", "quote-only"] if plain else ["--plugin-dir", str(hook), "--agent", "citation-guard:quote-only"]
run = subprocess.run(["claude", "-p", *agent, "--allowedTools", "WebSearch,WebFetch", "--", sys.argv[1]], capture_output=True, text=True)
if run.returncode:
    sys.exit(f"Claude could not answer: {run.stderr.strip() or run.stdout.strip()}")
if not run.stdout.strip():
    sys.exit("No answer passed the citation check, so nothing is shown.")
check = subprocess.run([sys.executable, hook / "scripts/check.py", "--verbatim", "-"], input=run.stdout,
                       capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": project})
if check.returncode:
    sys.exit("Answer withheld, because it did not pass the citation check:\n" + (check.stdout or check.stderr))
print(run.stdout.strip())
