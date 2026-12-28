#!/usr/bin/env python3
"""Hook 2: is every citation from the accepted library, and is its quote word for word in the source?

The hook downloads the source itself and compares text. No model call."""
import concurrent.futures
import pathlib
import re

import citelib as c

DEFINITION = re.compile(
    r"""^(?:["\u201c](?P<quote>.+)["\u201d]\s*(?:[-\u2013\u2014|,:]\s*)?)?(?:<(?P<angled>[^<>"]+)>|(?P<source>[^\s<>"]+))$""", re.S)
NUMBER_WORDS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
NUMBER_WORDS.update(thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)
SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
NUMBER = re.compile(
    r"(?<![\w.])(?<![A-Za-z]-)(\d[\d,]*(?:\.\d+)?|[a-z]+)(?:\s*(%|percent\b|per cent\b)|[\s-]+(thousand|million|billion|trillion)\b)?",
    re.I)
STOP = set("""a an the and or but if of in on at to for from by with as is are was were be been being it its
this that these those they their there he she his her we our you your i not no than then so such can could may
might will would should do does did has have had which who whom what when where how why also more most very about
into over under between other some any all each one two""".split())


def numbers(text, spelled):
    found = {}
    for m in NUMBER.finditer(text):
        raw = m.group(1).lower()
        if raw[0].isdigit():
            value = float(raw.replace(",", ""))
        elif spelled and raw in NUMBER_WORDS:
            value = float(NUMBER_WORDS[raw])
        else:
            continue
        value *= SCALE.get((m.group(3) or "").lower(), 1)
        found[(round(value, 6), bool(m.group(2)))] = m.group(0).strip()
    return found


def stems(text):
    return {w.lower()[:5] for w in c.words(text) if len(w) > 2 and w.lower() not in STOP}


def guard(event, root, cfg):
    """The agent may not create or alter the evidence it is checked against."""
    if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") not in ("Write", "Edit"):
        return
    root = pathlib.Path(root).resolve()
    path = pathlib.Path(event.get("cwd") or ".", event["tool_input"]["file_path"]).resolve()
    for name in (c.CACHE_DIR, cfg["library_dir"], ".claude"):
        if path.is_relative_to((root / name).resolve()):
            raise c.Refuse(f"QUOTE CHECK: {name}/ is read-only for you. Sources and checks cannot be edited.")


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
        shown = c.body_quotes(u)
        for q in shown:
            q = re.sub(r"[.,;:]$", "", q)
            if all(c.find_quote(q, texts[cites[r][1]], False) == "missing" for r in live):
                problems.append(f'These quoted words are not in the cited source: "{c.clip(q, 160)}"')
        evidence = []
        for r in live:
            quote, source = cites[r]
            if quote:
                evidence.append(quote)
                continue
            results = [verify(r, q, source) for q in shown]
            if not results:
                problems.append(f"[^{r}] has no quote. Put the exact supporting sentence in the footnote.")
            elif None not in results:
                problems.append(results[0])
            evidence += shown
        proof = c.plain(" ".join(evidence))
        if u.kind == "quote" or not proof:
            continue
        if cfg["check_numbers"]:
            have = numbers(proof, True)
            for key, label in numbers(u.text, False).items():
                if key not in have:
                    problems.append(f'The number "{label}" is not in the quote cited for: "{c.clip(u.text)}"')
        shared = stems(u.text) & stems(proof)
        if len(shared) < min(cfg["min_shared_words"], len(stems(u.text))):
            problems.append(f'The quote does not appear to be about this statement: "{c.clip(u.text)}"')
    return problems, []


HEADING = """QUOTE CHECK: blocked. Every quote must match its source word for word. Do not quote from memory or from
a WebFetch answer, which is a paraphrase. Open the saved page text in .citations/ and copy from there. Sentences that are not next to each other in the source need separate footnotes."""

if __name__ == "__main__":
    c.run_gate(check, HEADING, guard)
