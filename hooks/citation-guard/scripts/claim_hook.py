#!/usr/bin/env python3
"""Hook 1: does this sentence make a claim, and is the claim a cited direct quote?

Every statement must be a direct quote with a citation, unless it matches one of the short exemptions
below. The writer's own words around a quote can only introduce it. In footnoted mode, a statement may also be in the
writer's own words, if it has a footnote.
Fixed rules only, no model call."""
import re

import citelib as c

# These cancel every exemption: "I think 70% of bugs..." is still a factual claim.
FACTUAL = re.compile(
    r"\d|\b(?:percent|dozens|hundreds|thousands|millions?|billions?|trillions?)\b"
    r"|\b(?:stud(?:y|ies)|research(?:ers)?|surveys?|experts?|scientists?|evidence|statistics|data)\s+"
    r"(?:\w+\s+)?(?:show|find|found|say|suggest|indicate|prove|confirm|agree|reveal|report)"
    r"|\baccording to\b|\bbecause\b|\bdue to\b|\bproven\b|\bthe fact that\b|\b(?:given|considering) that\b|\bas (?:shown|reported) (?:by|in)\b", re.I)
OPINION = re.compile(
    r"^(?:(?:so|but|and|overall|personally|for my part),?\s+)?"
    r"(?:I(?:'d| would)? (?:\w+ )?(?:think|believe|argue|suspect|prefer|doubt|recommend|suggest|hope)\b"
    r"|in my (?:view|opinion|judg(?:e)?ment)\b|my (?:view|opinion|recommendation) is\b)", re.I)
# A second clause can smuggle in a claim: "I think so, and the moon is made of cheese."
SECOND_CLAUSE = re.compile(r";|, (?:and|but|so|since|while|which|as|yet)\b", re.I)
PROCESS = re.compile(
    r"^(?:I|I've|I have|I'll|I will|we|we've) (?:\w+ )?(?:wrote|written|saved|searched|read|checked|"
    r"could not|couldn't|cannot|can't|did not|didn't|was unable|found no|looked|stopped|left|removed|"
    r"cite|cited|write|save|search|check)\b(?!.*\bthat\b)", re.I)
ABOUT_TEXT = re.compile(
    r"^(?:this|the|my) (?:essay|report|section|article|draft|document|summary|note|answer|file) "
    r"(?:is (?:saved |now )?(?:at|in)|covers|asks|argues|looks at|starts|begins|ends|is organi[sz]ed)\b"
    r"|^(?:here (?:is|are) (?:the|what|my)|the following (?:section|quotes?|passages?))\b", re.I)
NO_SOURCE = re.compile(r"^No (?:verifiable )?source (?:was )?found(?: for [^.]{1,120})?\.?$", re.I)


# Around a quote, these would be the writer making the claim instead of the source.
OWN_CLAIM = re.compile(
    r"\d|\b(?:percent|dozens|hundreds|thousands|millions?|billions?|trillions?|because|due to|proves?|proven|therefore|"
    r"which means|this means|so that)\b", re.I)


def around_quote(unit, cfg, mode):
    """Return what is wrong with the writer's own words in a cited sentence, or None."""
    if unit.kind == "quote":
        return None
    if not c.body_quotes(unit):
        if mode == "footnoted":
            return None  # hooks 2 and 3 hold it against the original in its footnote
        return "Paraphrase, not a direct quote"
    own = c.QUOTED.sub(" ", unit.text)
    hit = OWN_CLAIM.search(own)
    if hit:
        return f'Your own words make a claim ("{hit.group()}"). Only introduce the quote'
    if len(c.words(own)) > cfg["max_own_words"]:
        return f"More than {cfg['max_own_words']} of your own words around the quote"
    return None


def exemption(unit, extra):
    """Name the exemption this unit falls under, or None if it needs a citation."""
    text = re.sub(r"(?<!\S)\S*[/\\]\S*|\b[\w-]+\.(?:md|txt|html|pdf)\b", "file", unit.text)
    if NO_SOURCE.match(unit.text):
        return "no source"
    long_quote = any(len(c.words(q)) >= 5 for q in c.body_quotes(unit))
    if FACTUAL.search(text) or long_quote or unit.kind == "quote":
        return None
    if unit.kind == "heading":
        return "heading"
    if unit.kind == "row":
        return None
    count = len(c.words(text))
    if text.endswith("?"):
        return "question"
    if count <= 3 and not re.search(r"[.!]$", text):
        return "label"
    if unit.before_quote and text.endswith(":") and count <= 8:
        return "lead-in"
    for name, rule in (("opinion", OPINION), ("process", PROCESS), ("about this text", ABOUT_TEXT)):
        if rule.search(text) and not SECOND_CLAUSE.search(text):
            return name
    if any(re.search(p, unit.text, re.I) for p in extra):
        return "custom"
    return None


# A sentence that only connects the evidence brings none of its own, so it can't hold these.
NEW_FACT = re.compile(
    r"\d|\b(?:percent|dozens|hundreds|thousands|millions?|billions?|trillions?)\b|\baccording to\b"
    r"|\b(?:other|many|most|several|some|earlier|previous|recent) (?:stud(?:y|ies)|research(?:ers)?|surveys?|experts?|scientists?)\b", re.I)


def connecting(units, cfg):
    """Return [(unit, refs)] for uncited sentences that may only connect the cited ones in their own paragraph.
    Hook 3 decides whether they do."""
    refs = {}
    for u in units:
        refs.setdefault(u.block, []).extend(r for r in u.refs if r not in refs.get(u.block, []))
    return [(u, refs[u.block]) for u in units
            if u.kind == "sentence" and not u.refs and refs[u.block] and not c.body_quotes(u)
            and not NEW_FACT.search(u.text) and exemption(u, cfg["extra_exempt_patterns"]) is None]


def check(text, root, cfg, mode):
    units, _, _ = c.parse(text)
    problems, passed = [], []
    links = {id(u) for u, _ in connecting(units, cfg)} if mode == "footnoted" else set()
    for u in units:
        if mode == "verbatim":
            if not (NO_SOURCE.match(u.text) or (u.kind == "quote" and u.refs)):
                problems.append(f'Not a cited quotation: "{c.clip(u.text)}"')
            continue
        if u.refs:
            why = around_quote(u, cfg, mode)
            if why:
                problems.append(f'{why}: "{c.clip(u.text)}"')
            continue
        if id(u) in links:
            continue
        why = exemption(u, cfg["extra_exempt_patterns"])
        if why is None:
            problems.append(f'Needs a citation: "{c.clip(u.text)}"')
        elif why not in ("heading", "label", "question", "no source"):
            passed.append(f'  {why}: "{c.clip(u.text)}"')
    notes = ["Passed without a citation:\n" + "\n".join(passed)] if passed else []
    return problems, notes


ESSAY = """CLAIM CHECK: blocked. Say it in the source's words. Every statement must be a direct quote with a footnote:
The authors found that "[b]reed offers little predictive value for individuals."[^1]

[^1]: "The full original sentence, copied exactly." https://example.com/page
Quote the source, delete the statement, or, only if it truly is your opinion, begin it with "I think"."""
FOOTNOTED = """CLAIM CHECK: blocked. Every statement needs a footnote that holds the source's own sentence:
Breed says little about how one dog will behave.[^1]

[^1]: "The full original sentence, copied exactly." https://example.com/page
A sentence that only connects the cited ones in its paragraph needs no footnote, if it holds no figures.
Cite a source for the statement, delete it, or, only if it truly is your opinion, begin it with "I think"."""
VERBATIM = """CLAIM CHECK: blocked. Only quotations are allowed here, in this form:
> Full sentence copied exactly from the source [^1]

[^1]: https://example.com/page
If nothing supports an answer, reply only: No source found."""

if __name__ == "__main__":
    c.run_gate(check, {"essay": ESSAY, "footnoted": FOOTNOTED, "verbatim": VERBATIM})
