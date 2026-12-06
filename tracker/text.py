"""Small text helpers shared by subscription finding and merchants."""

from __future__ import annotations

import re

MAX_KEY_WORDS = 3
_TOKEN = re.compile(r"[^\s*#]+")


def merchant_pattern(description: str) -> str:
    """The start of a description, up to the first word with a digit (at most 3 words).

    Taken from the description as written, so it can be used as a "contains" rule.
    """
    description = str(description or "")
    words = []
    for match in _TOKEN.finditer(description):
        if any(ch.isdigit() for ch in match.group()) or len(words) == MAX_KEY_WORDS:
            break
        words.append(match)
    if not words:
        return ""
    return description[words[0].start() : words[-1].end()].strip()
