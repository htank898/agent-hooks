# citation-guard

Three Claude Code hooks that stop a research agent from saving or finishing with a claim that lacks a verified, word-for-word citation to a primary source in your library of accepted materials. The first two use fixed rules and make no model calls. The third uses fixed rules first, then a small model.

| Hook | Question it answers | What it does |
|---|---|---|
| `claim_hook.py` | Does this sentence need a citation? | Blocks every statement without one. Questions, headings, short labels, "I think" opinions and notes such as "I saved the report" pass. Numbers, "studies show", "because" and similar wording cancel those exemptions. |
| `quote_hook.py` | Is the citation real? | Opens the source itself and blocks unless the source is in the library, the quote matches word for word, the quote is a full sentence, any number in the claim is in the quote, and the two share key words. |
| `primary_hook.py` | Is this a primary source for this exact claim? | Blocks quotes in which the source repeats other people's work. Obvious cases ("Smith et al.", "previous studies") are caught by rule. For the rest, a small Claude model reads the quote in its surroundings. |

The third hook judges each claim, not each document, because a paper is primary for its own results and secondary for what it cites. It runs when the agent saves or finishes, not at session end, because Claude Code can't send work back after a session has ended. To save usage, it only runs on text that passes the first two hooks, and it reuses its verdicts. If the model can't be reached, the text is blocked.

A small helper, `source_hook.py`, saves the real text of each accepted page after WebFetch. WebFetch usually gives the agent another model's answer about a page, so quotes taken from it are unreliable.

## Set up

Needs Python 3.9 or later, and Claude Code 2.1.295 or later. PDFs also need `pdftotext` (from poppler).

1. Install the plugin: `/plugin marketplace add htank898/agent-hooks`, then `/plugin install citation-guard@agent-hooks`.
2. Copy `library-starter/` into your project and rename it `library`. Put accepted files in it, and list accepted web pages in `library/accepted.txt`. An address ending in `/` accepts every page below it. The addresses there now are examples.

The third hook starts Claude itself, so Claude Code must be signed in on that computer. If you use an API key instead of signing in, check that hooks can see it.

## Use

The hooks check only this plugin's two agents. The rest of your Claude Code work is left alone.

- **Essays and reports:** ask Claude to use the `citation-guard:cited-researcher` agent, or start with `claude --agent citation-guard:cited-researcher`.
- **Quote-only chatbot:** in your project, run `python3 <plugin folder>/scripts/ask.py "your question"`. It prints an answer only if every word is a verified quote.
- **Check a file by hand or in CI:** `python3 <plugin folder>/scripts/check.py essay.md`. It exits with 1 if anything fails.

Citations look like this:

    Ownership is the most unique feature of Rust.[^1]

    [^1]: "One full sentence copied exactly from the source." https://example.com/page

To change a setting from `config/defaults.json`, put it in `.claude/citation-guard.json` in your project. Set `accept_sources` to `any` to allow secondary sources too, and `judge_model` to choose the model for the third hook. Set `library_only` to `false` to accept any public web page.

## What it cannot guarantee

- **Meaning.** The hooks prove that a quote is real. They cannot prove that it supports the sentence next to it. The quote-only agent avoids this, because it adds no wording of its own.
- **Primary or secondary.** The third hook's model can be wrong, so its verdicts and reasons are kept in `.citations/primary.json` for you to read.
- **Opinions.** "I think Rust is elegant" passes. A claim dressed up as an opinion can pass too, so each opinion let through is listed on screen.
- **Code blocks** marked with a language are not checked.
- **The final chat message.** Claude Code lets a turn end after 8 blocks in a row. Files are never saved unless they pass, and `ask.py` checks again before printing. A plain chat reply can still appear unverified.
- **Other tools.** The agents have no shell. If you give them one, they could write files without the hooks seeing it.
- **Pages that need JavaScript or a login** cannot be read. Save a copy in `library/`.

Accepted web pages are kept for 24 hours in `.citations/`, with the time and a fingerprint of each download. Everything the hooks blocked is listed in `.citations/blocks.jsonl`.

## Tests

`python3 -m unittest discover plugins/citation-guard/tests`
