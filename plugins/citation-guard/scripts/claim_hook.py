#!/usr/bin/env python3
"""Hook 1: does this sentence need a citation, and does it have one?

Every statement needs a citation unless it matches one of the short exemptions below.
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


def check(text, root, cfg, mode):
    units, _, _ = c.parse(text)
    problems, passed = [], []
    for u in units:
        if mode == "verbatim":
            if not (NO_SOURCE.match(u.text) or (u.kind == "quote" and u.refs)):
                problems.append(f'Not a cited quotation: "{c.clip(u.text)}"')
            continue
        if u.refs:
            continue
        why = exemption(u, cfg["extra_exempt_patterns"])
        if why is None:
            problems.append(f'Needs a citation: "{c.clip(u.text)}"')
        elif why not in ("heading", "label", "question", "no source"):
            passed.append(f'  {why}: "{c.clip(u.text)}"')
    notes = ["Passed without a citation:\n" + "\n".join(passed)] if passed else []
    return problems, notes


ESSAY = """CLAIM CHECK: blocked. Each statement below needs a footnote on that same sentence, like this:
Claim in your words.[^1]

[^1]: "One full sentence copied exactly from the source" https://example.com/page
Add a citation, delete the statement, or, only if it truly is your opinion, begin it with "I think"."""
VERBATIM = """CLAIM CHECK: blocked. Only quotations are allowed here, in this form:
> Full sentence copied exactly from the source [^1]

[^1]: https://example.com/page
If nothing supports an answer, reply only: No source found."""

if __name__ == "__main__":
    c.run_gate(check, {"essay": ESSAY, "verbatim": VERBATIM})
