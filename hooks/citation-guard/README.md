# citation-guard

Three Claude Code hooks that stop a research agent from inventing citations. Every claim must be a direct quote, in the text itself, from a source in your library of accepted materials. Anything else can't be saved. The first two hooks use fixed rules and make no model calls. The third asks a small model.

| Hook | Question it answers | What it does |
|---|---|---|
| `claim_hook.py` | Is every claim a cited direct quote? | Blocks statements without a quote and a footnote. The writer's own words can only introduce a quote. They can't contain numbers or claims, and are limited to 15 words. Questions, headings, short labels, "I think" opinions and notes such as "I saved the report" pass. |
| `quote_hook.py` | Does the quote match the source? | Opens the source itself. Blocks unless the source is in the library, the original sentence is in it word for word, and the quote in the text matches that original apart from marked edits. |
| `judge_hook.py` | Is the quote faithful? | Blocks quotes whose cuts, brackets or introduction change what the original means. |

The `footnoted-researcher` agent has a looser rule, described under "Footnoted claims".

A citation looks like this. The reader sees the quote in the text and the untouched original in the footnote:

    The authors found that "[b]reed offers little predictive value for individuals ..."[^1]

    [^1]: "Breed offers little predictive value for individuals, explaining just 9% of variation in behavior." https://example.com/page

If the quote in the text is already one or more full, unedited sentences, the footnote can hold just the address.

## Edited quotes

Two edits are allowed: `...` where words were left out, and `[brackets]` around words that were added or swapped. Fixed rules check that:

- all other words match the original, in the same order
- no "not", "no", "only", "may", "suggest" or similar word was cut from the middle, swapped or added
- the quote doesn't start just after a "not" that it depends on
- no number was changed
- there are at most 4 edits, and most of the words are the source's own

Rules can't tell whether `[the dogs]` is the right name for "they", or whether a cut hid a condition. So the third hook's model gets the original, the list of edits, the sentence as written and the text around the original, and blocks the quote if the meaning has shifted or it can't tell.

The third hook runs when the agent saves or finishes, not at session end, because Claude Code can't send work back after a session has ended. To save usage, it only runs on text that passes the first two hooks, skips quotes that stand alone and unedited, and reuses its verdicts. If the model can't be reached, the text is blocked.

A small helper, `source_hook.py`, saves the real text of each accepted page after WebFetch. WebFetch usually gives the agent another model's answer about a page, so quotes taken from it are unreliable.

## Footnoted claims

This is off until a project allows it. Put `{"allow_own_words": true}` in `.claude/citation-guard.json` in your project. While it is `false`, every claim must be a direct quote, whichever agent writes.

With it on, the `citation-guard:footnoted-researcher` agent may put a claim in its own words. The claim still needs a footnote with the full original sentence:

    Breed says little about how one dog will behave.[^1]

    [^1]: "Breed offers little predictive value for individuals, explaining just 9% of variation in behavior." https://example.com/page

Fixed rules check that the original is in the source word for word, and that every number in the claim is in the original. The third hook's model then decides whether the original supports the claim as worded, and blocks it if the claim says more. Sentences that do quote follow the same rules as before.

A sentence without a footnote passes if it only connects the cited ones in its own paragraph, such as "The gain did not reach everyone." It can't hold figures or refer to other research, and the same model blocks it if it adds a fact, a cause or advice that the cited sentences don't give.

This leans more on the model's judgment than quotes do, so use it only where paraphrase is wanted.

## Set up

Needs Python 3.9 or later, and Claude Code 2.1.295 or later. PDFs also need `pdftotext` (from poppler).

1. Install the plugin: `claude plugin install citation-guard --marketplace htank898/context-engineering-tools`. Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook. The agents' names then have no `citation-guard:` in front.
2. Copy `library-starter/` into your project and rename it `library`. Put accepted files in it, and list accepted web pages in `library/accepted.txt`. An address ending in `/` accepts every page below it. The addresses there now are examples.

The third hook starts Claude itself, so Claude Code must be signed in on that computer. If you use an API key instead of signing in, check that hooks can see it.

## Use

The hooks check only this plugin's three agents. The rest of your Claude Code work is left alone.

- **Essays and reports:** ask Claude to use the `citation-guard:cited-researcher` agent, or start with `claude --agent citation-guard:cited-researcher`.
- **Reports in your own words, with footnotes:** use `citation-guard:footnoted-researcher`, once the project allows it.
- **Quote-only chatbot:** in your project, run `python3 <hook folder>/scripts/ask.py "your question"`. It prints an answer only if every word is a verified quote.
- **Check a file by hand or in CI:** `python3 <hook folder>/scripts/check.py essay.md`. Add `--footnoted` for a text with footnoted claims, in a project that allows them. It exits with 1 if anything fails.

To change a setting from `config/defaults.json`, put it in `.claude/citation-guard.json` in your project. Set `judge_model` to choose the model for the third hook. Set `library_only` to `false` to accept any public web page.

## What it cannot guarantee

- **The model's judgment.** Whether a quote is faithful comes down to a small model, which can be wrong. Its verdicts and reasons are kept in `.citations/verdicts.json` for you to read.
- **Secondhand sources.** A quote can be real and faithful, and still repeat what someone else found. The agents are told to prefer a source's own results, but nothing blocks the others.
- **What the whole piece implies.** A full sentence quoted without edits or an introduction passes, even where its surroundings would change how it reads. Each quote is checked on its own. Choosing only quotes that favor one side, or asking a loaded question, is not caught.
- **Opinions.** "I think Rust is elegant" passes. A claim dressed up as an opinion can pass too, so each opinion let through is listed on screen.
- **Code blocks** marked with a language are not checked.
- **The final chat message.** Claude Code lets a turn end after 8 blocks in a row. Files are never saved unless they pass, and `ask.py` checks again before printing. A plain chat reply can still appear unverified.
- **Other tools.** The agents have no shell. If you give them one, they could write files without the hooks seeing it.
- **Pages that need JavaScript or a login** cannot be read. Save a copy in `library/`.

Accepted web pages are kept for 24 hours in `.citations/`, with the time and a fingerprint of each download. Everything the hooks blocked is listed in `.citations/blocks.jsonl`.

## Tests

`python3 -m unittest discover tests/citation-guard`

Those use scripted answers. `python3 tests/citation-guard/live_judge.py 5` tries the prompts of the third hook on a real model, and shows how often each verdict was right.
