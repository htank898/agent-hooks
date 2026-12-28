#!/usr/bin/env python3
"""Helper, not a gate. After WebFetch, save the page's real text and tell the agent where it is.

WebFetch usually returns another model's answer about a page, not the page, so quotes
taken from it would fail the quote check."""
import json
import sys

import citelib as c

event = json.load(sys.stdin)
if event.get("agent_type") not in c.AGENTS:
    sys.exit()
url = (event.get("tool_input") or {}).get("url", "")
try:
    c.load_source(url, c.root_of(event), c.load_config())
    note = (f"The word-for-word text of this page is saved at {c.snapshot_path(url, c.root_of(event))}, one "
            "paragraph per line. The WebFetch answer above can be a paraphrase. Quotes are checked against the saved text.")
except c.SourceError as e:
    note = f"This page cannot be cited, because the quote check cannot read it: {e}."
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": note}}))
