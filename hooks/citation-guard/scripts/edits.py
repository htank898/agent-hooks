"""Compare an edited quote with its original, by fixed rules.

Two edits are allowed: "..." where words were left out, and [square brackets] around words the
writer added or put in place of others. Everything else must match word for word."""
import re

import citelib as c

TOKEN = re.compile(r"(\[[^\[\]]*\]|\.(?: ?\.){2,3})")
# Leaving out or replacing one of these can reverse a sentence or make it sound more certain.
WEIGHTY = re.compile(
    r"\b(?:not|no|never|none|nor|neither|cannot|without|unless|except|only|hardly|rarely|may|might|could|possibly|"
    r"perhaps|probably|likely|unlikely|little|few|suggest(?:s|ed|ing)?|appear(?:s|ed)?|seem(?:s|ed)?|if)\b|\w+n't\b", re.I)
NEGATIVE = re.compile(r"\b(?:not|no|never|none|nor|neither|cannot|without|unless|hardly|rarely)\b|\w+n't\b", re.I)
REPLACED_LIMIT = 8


def same(text):
    """Quotation marks inside a quotation may be single or double."""
    return c.plain(text).replace('"', "'")


def is_edited(quote):
    return bool(TOKEN.search(c.plain(quote)))


def own_text(quote):
    """The words of the quote that are the source's, without the writer's brackets."""
    return TOKEN.sub(" ", c.plain(quote))


def compare(quote, original, cfg):
    """Return (problem or None, list of edits in plain words)."""
    quote, original = same(quote), same(original)
    # An ellipsis at either end only says that the sentence goes on, which outside() reports anyway.
    quote = re.sub(r"^(?:\[?\.(?: ?\.){2,3}\]?\s*)|(?:\s*\[?\.(?: ?\.){2,3}\]?)$", "", quote).rstrip(".,;:")
    at = original.find(quote)
    if at >= 0 and not re.search(r"\w$", original[:at]) and not re.match(r"\w", original[at + len(quote):]):
        return outside(original, at, at + len(quote), [])
    parts = [p for p in TOKEN.split(quote) if p.strip()]
    marks = [p for p in parts if TOKEN.fullmatch(p)]
    if not marks:
        return "the words do not match the original", []
    if len(marks) > cfg["max_edits_per_quote"]:
        return f"it has more than {cfg['max_edits_per_quote']} edits. Quote less, or use two quotes", []
    added = sum(len(c.words(m)) for m in marks)
    if added * 2 > len(c.words(own_text(quote))):
        return "too many of its words are in brackets. Most of a quote must be the source's own words", []

    pattern, groups, pos = "", [], 0
    for n, part in enumerate(parts):
        end = pos = quote.index(part, pos) + len(part)
        if TOKEN.fullmatch(part):
            cut = not re.search(r"\w", part)  # "..." and [...] both mean words left out
            glued_left = bool(re.search(r"\w$", quote[:end - len(part)]))
            glued_right = bool(re.match(r"\w", quote[end:]))
            groups.append((part, cut))
            if cut:
                pattern += r"(.*?)"
            elif glued_left or glued_right:
                pattern += r"(\w*)"  # a changed letter or ending: "[B]reed", "show[ed]"
            elif n == 0:
                pattern += r"(\S+\s+|)"  # what an opening bracket replaced can't be known beyond one word
            else:
                pattern += r"((?:\s*\S+){0,%d}?\s*)" % REPLACED_LIMIT
        else:
            text = part.strip()
            if n and TOKEN.fullmatch(parts[n - 1]) and not re.search(r"\w", parts[n - 1]):
                text = text.lstrip(",;:. ")
            if n + 1 < len(parts) and not re.search(r"\w", parts[n + 1]):
                text = text.rstrip(",;:. ")
            if not text:
                continue
            before = "" if n and not part[0].isspace() and TOKEN.fullmatch(parts[n - 1]) else r"(?<!\w)"
            after = "" if n + 1 < len(parts) and not part[-1].isspace() else r"(?!\w)"
            pattern += r"\s*" + before + re.escape(text) + after + r"\s*"
    found = re.search(pattern, original)
    if not found:
        return "the words outside the brackets do not match the original, in the same order", []

    notes = []
    for (mark, cut), gone in zip(groups, found.groups()):
        gone = gone.strip()
        inside = mark.strip("[]").strip()
        if cut:
            if not c.words(gone):
                return "it has an ellipsis where nothing was left out", []
            notes.append(f'left out "{gone}"')
            hit = WEIGHTY.search(gone)
            if hit:
                return f'it leaves out "{hit.group()}", which can change the meaning. Keep that part', []
            continue
        if gone.lower() == inside.lower():
            continue  # a capital letter changed to fit the sentence
        if not gone and mark is groups[-1][0] and quote.endswith(mark):
            gone = original[found.end():].strip(" .!?'\")")  # a closing bracket stands for something in the rest
            notes.append(f'ended with [{inside}] where the original goes on "{gone}"')
            return outside(original, found.start(), len(original), notes)
        notes.append(f'replaced "{gone}" with [{inside}]' if gone else f"added [{inside}]")
        for old, new in ((gone, inside), (inside, gone)):
            hit = WEIGHTY.search(old)
            if hit and hit.group().lower() not in new.lower():
                return f'the brackets add or remove "{hit.group()}", which can change the meaning', []
        for number in re.findall(r"\d[\d,.]*", gone + " " + inside):
            if number.rstrip(".,") not in inside or number.rstrip(".,") not in original:
                return f'the brackets change or add the number "{number}"', []
    return outside(original, found.start(), found.end(), notes)


def outside(original, start, end, notes):
    """Look at what comes before and after the quoted part of the original."""
    head = re.split(r"[.!?]['\")]*\s", original[:start])[-1].strip()
    tail = original[end:].strip(" .!?'\")")
    hit = NEGATIVE.search(head)
    if hit:
        return f'it starts after "{hit.group()}" in the original, which can change the meaning. Start the quote earlier', []
    if c.words(head):
        notes = [f'starts after "{head}"'] + notes
    if c.words(tail):
        notes = notes + [f'stops before "{tail}"']
    return None, notes
