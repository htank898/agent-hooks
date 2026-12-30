#!/usr/bin/env python3
"""Hook 2: is every citation from the accepted library, and does each quote match its source word for word?

The hook downloads the source itself and compares text. In the writing, a quote may use
"..." and [brackets]. The footnote then holds the untouched original. No model call."""
import concurrent.futures
import pathlib
import re

import citelib as c
import edits

DEFINITION = re.compile(
    r"""^(?:["\u201c](?P<quote>.+)["\u201d]\s*(?:[-\u2013\u2014|,:]\s*)?)?(?:<(?P<angled>[^<>"]+)>|(?P<source>[^\s<>"]+))$""", re.S)

def guard(event, root, cfg):
    """The agent may not create or alter the evidence it is checked against."""
    if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") not in ("Write", "Edit"):
        return
    root = pathlib.Path(root).resolve()
    path = pathlib.Path(event.get("cwd") or ".", event["tool_input"]["file_path"]).resolve()
    for name in (c.CACHE_DIR, cfg["library_dir"], ".claude"):
        if path.is_relative_to((root / name).resolve()):
            raise c.Refuse(f"QUOTE CHECK: {name}/ is read-only for you. Sources and checks cannot be edited.")


NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def own_words(unit, refs, cites):
    """A claim in the writer's own words: the originals must be there to hold it against, and its numbers must be theirs."""
    bare = [r for r in refs if not cites[r][0]]
    if bare:
        return [f'[^{r}] must hold the full original sentence and then the address, because the claim is in your own '
                f'words: "{c.clip(unit.text)}"' for r in bare]
    theirs = {n.replace(",", "") for r in refs for n in NUMBER.findall(c.plain(cites[r][0]))}
    odd = [n for n in NUMBER.findall(unit.text) if n.replace(",", "") not in theirs]
    return [f'The number {odd[0]} is not in the original it cites: "{c.clip(unit.text)}"'] if odd else []


def check(text, root, cfg, mode):
    units, defs, dupes = c.parse(text)
    problems = [f"[^{d}] is defined more than once." for d in dupes]
    used = {r for u in units for r in u.refs}
    problems += [f"[^{r}] is used but never defined." for r in sorted(used - set(defs))]
    problems += [f"[^{r}] is defined but never used." for r in sorted(set(defs) - used)]

    cites = {}
    for ref, body in defs.items():
        m = DEFINITION.match(body.strip())
        if m:
            cites[ref] = (m.group("quote"), m.group("angled") or m.group("source"))
        else:
            problems.append(f'[^{ref}] must be only "exact quote" and then a web address or a path in '
                            f"{cfg['library_dir']}/. Titles and author names cannot be checked, so leave them out.")

    sources = {s for _, s in cites.values()}
    texts, bad = {}, {}

    def load(source):
        try:
            return source, c.load_source(source, root, cfg), None
        except c.SourceError as e:
            return source, None, str(e)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for source, body, error in pool.map(load, sorted(sources)):
            if error:
                bad[source] = error
            else:
                texts[source] = body
    problems += [f"Source could not be verified: {s}: {e}. Use another "
                 f"source from {cfg['library_dir']}/, or tell the person what is missing." for s, e in bad.items()]

    def verify(ref, quote, source):
        """The full test, for a quote that serves as evidence."""
        if len(c.words(quote)) < cfg["min_quote_words"]:
            return f'[^{ref}] quote is too short to be evidence (minimum {cfg["min_quote_words"]} words): "{quote}"'
        found = c.find_quote(quote, texts[source], cfg["whole_sentence_quotes"])
        if found == "missing":
            return f'[^{ref}] quote is NOT in {source}: "{c.clip(quote, 160)}"'
        if found == "clipped":
            return f'[^{ref}] quote is cut from a longer sentence. Copy the full sentence: "{c.clip(quote, 160)}"'

    def match(ref, quote, original, source):
        """Compare a quote in the writing with the original in its footnote, or with the source."""
        if original is None:
            if edits.is_edited(quote) and c.find_quote(quote, texts[source], False) == "missing":
                return (f'[^{ref}] this quote was edited, so its footnote must hold the full original sentence and then '
                        f'the address: "{c.clip(quote, 160)}"')
            why = verify(ref, re.sub(r"[,;:]$", "", quote), source)
            return why and why.replace("Copy the full sentence:", "Copy the full sentence, or put it in the footnote:")
        if mode == "verbatim" and edits.is_edited(quote):
            return f'[^{ref}] quotes cannot be edited here: "{c.clip(quote, 160)}"'
        if len(c.words(edits.own_text(quote))) < cfg["min_quote_words"]:
            return f'[^{ref}] quote is too short (minimum {cfg["min_quote_words"]} words from the source): "{quote}"'
        why, _ = edits.compare(quote, original, cfg)
        return why and f'[^{ref}] quote does not hold up against its original, because {why}: "{c.clip(quote, 160)}"'

    failed = set()
    for ref, (quote, source) in cites.items():
        if quote and source in texts:
            p = verify(ref, quote, source)
            if p:
                problems.append(p)
                failed.add(ref)

    for u in units:
        live = [r for r in u.refs if r in cites and cites[r][1] in texts]
        if not live or len(live) != len(u.refs) or failed & set(live):
            continue  # already reported above
        if mode == "footnoted" and not c.body_quotes(u):
            problems += own_words(u, live, cites)
            continue
        proven = set()
        for q in c.body_quotes(u):
            results = {r: match(r, q, *cites[r]) for r in live}
            good = {r for r, why in results.items() if why is None}
            proven |= good
            if not good:
                problems.append(next(iter(results.values())))
        for r in live:
            if r not in proven and c.body_quotes(u) and len(live) > 1:
                problems.append(f"[^{r}] does not belong to any quote in its sentence.")
    return problems, []


HEADING = """QUOTE CHECK: blocked. Every quote must match its source word for word, apart from "..." for words left out and
[brackets] for words added or swapped. Do not quote from memory or from
a WebFetch answer, which is a paraphrase. Open the saved page text in .citations/ and copy from there. Sentences that are not next to each other in the source need separate footnotes."""

if __name__ == "__main__":
    c.run_gate(check, HEADING, guard)
