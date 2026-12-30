"""A small Rust lexer: enough to tell code from comments, strings and tests."""
from __future__ import annotations

import re

_RAW = re.compile(r'(?:b|c)?r(#*)"')
_CHAR = re.compile(r"b?'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.)|[^\\'\n])'")
_TEST_ATTR = re.compile(r"#\[\s*(?:cfg\s*\(\s*(?:all\s*\(\s*)?test\b|(?:\w+\s*::\s*)*test\b)[^\]]*\]")


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def mask(src: str) -> tuple[str, str]:
    """Return (code, code_and_strings), both the same length as src.

    The first has comments and string contents blanked. The second has only
    comments blanked.
    """
    code: list[str] = []
    strings: list[str] = []
    i, n = 0, len(src)

    def put(text: str, as_code: str, as_strings: str) -> None:
        code.append(as_code)
        strings.append(as_strings)

    while i < n:
        ch = src[i]
        if src.startswith("//", i):
            end = src.find("\n", i)
            end = n if end < 0 else end
            put(src[i:end], _blank(src[i:end]), _blank(src[i:end]))
        elif src.startswith("/*", i):
            depth, end = 1, i + 2
            while end < n and depth:
                if src.startswith("/*", end):
                    depth, end = depth + 1, end + 2
                elif src.startswith("*/", end):
                    depth, end = depth - 1, end + 2
                else:
                    end += 1
            put(src[i:end], _blank(src[i:end]), _blank(src[i:end]))
        elif ch in "rbc" and not _ident_before(src, i) and _RAW.match(src, i):
            opening = _RAW.match(src, i)
            close = src.find('"' + opening.group(1), opening.end())
            end = n if close < 0 else close + 1 + len(opening.group(1))
            put(src[i:end], _hollow(src[i:end]), src[i:end])
        elif ch == '"':
            end = i + 1
            while end < n and src[end] != '"':
                end += 2 if src[end] == "\\" else 1
            end = min(end + 1, n)
            put(src[i:end], _hollow(src[i:end]), src[i:end])
        elif ch == "'" and _CHAR.match(src, i):
            end = _CHAR.match(src, i).end()
            put(src[i:end], _hollow(src[i:end]), src[i:end])
        else:
            end = i + 1
            put(ch, ch, ch)
        i = end
    return "".join(code), "".join(strings)


def _ident_before(src: str, i: int) -> bool:
    return i > 0 and (src[i - 1].isalnum() or src[i - 1] == "_")


def _hollow(literal: str) -> str:
    """Keep the outer characters so that the literal stays visible as one."""
    if len(literal) < 2:
        return literal
    return literal[0] + _blank(literal[1:-1]) + literal[-1]


def test_lines(code: str) -> set[int]:
    """Line numbers inside items marked #[test] or #[cfg(test)]."""
    lines: set[int] = set()
    for attr in _TEST_ATTR.finditer(code):
        i, depth = attr.end(), 0
        while i < len(code):
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            elif code[i] == ";" and depth == 0:
                break
            i += 1
        lines.update(range(line_of(code, attr.start()), line_of(code, i) + 1))
    return lines


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1
