"""Extract the readable synopsis from a Suwayomi manga description.

keiyoushi extensions migrated to tachiyomix 1.7 structured manga fields
(``altTitles``, ``rating``, ``stats``, ``extraInfo``, ``externalLinks``).
On hosts that only implement the older extension API (Suwayomi-Server is
still on 1.6), the extension core appends those fields back into
``description`` through its ``MarkdownDescription`` fallback. This module
removes only those known generated sections so cards and AI summaries see
the synopsis alone, while clean descriptions pass through unchanged.
"""
from __future__ import annotations

import re
from typing import Any

# Rating line: five stars, score (0-100 / 10), optional vote count.
_RATING_LINE_RE = re.compile(r"^[★✬☆]{5} \d+(?:\.\d+)?(?: \(\d+\))?$")

# One stat token such as "👁 808,601" (number formatting is locale-dependent).
_STAT_TOKEN_RE = re.compile(
    r"^(?:👁|♥|🔖) [0-9][0-9\s,.'’\u00a0\u202f\u2009]*$"
)
_STAT_EMOJI_ORDER = {"👁": 0, "♥": 1, "🔖": 2}

# Generated extra-info section: "**Label:** value" (multiple fields joined by " · ").
_EXTRA_INFO_RE = re.compile(r"^\*\*[^*\n]+?:\*\* \S(?:.*\S)?$")

_TRAILING_LIST_HEADINGS = ("**Links:**", "**Alternative Names:**")


def _is_stats_line(line: str) -> bool:
    parts = line.split(" · ")
    if not parts or len(parts) > len(_STAT_EMOJI_ORDER):
        return False
    emojis: list[str] = []
    for part in parts:
        token = part.strip()
        if not _STAT_TOKEN_RE.fullmatch(token):
            return False
        emojis.append(token[0])
    if len(set(emojis)) != len(emojis):
        return False
    return emojis == sorted(emojis, key=_STAT_EMOJI_ORDER.__getitem__)


def _pop_trailing_paragraph(lines: list[str]) -> tuple[list[str], list[str]]:
    """Split off the last blank-line-delimited paragraph."""
    if not lines:
        return lines, []
    start = len(lines) - 1
    while start > 0 and lines[start - 1].strip() != "":
        start -= 1
    return lines[:start], lines[start:]


def _trim_trailing_blank_lines(lines: list[str]) -> list[str]:
    while lines and lines[-1].strip() == "":
        lines = lines[:-1]
    return lines


def _strip_trailing_metadata(lines: list[str]) -> list[str]:
    while True:
        prefix, block = _pop_trailing_paragraph(lines)
        if not block:
            break
        stripped = [line.strip() for line in block]
        is_list_section = (
            len(stripped) >= 2
            and stripped[0] in _TRAILING_LIST_HEADINGS
            and all(line.startswith("- ") and len(line) > 2 for line in stripped[1:])
        )
        is_extra_info = len(stripped) == 1 and bool(_EXTRA_INFO_RE.fullmatch(stripped[0]))
        if not (is_list_section or is_extra_info):
            break
        lines = _trim_trailing_blank_lines(prefix)
    return lines


def _strip_leading_rating_stats(lines: list[str]) -> list[str]:
    index = 0
    removed = False
    if index < len(lines) and _RATING_LINE_RE.fullmatch(lines[index].strip()):
        index += 1
        removed = True
    if index < len(lines) and _is_stats_line(lines[index].strip()):
        index += 1
        removed = True
    if not removed:
        return lines
    # The generated header is always separated from the synopsis by a blank line.
    if index < len(lines) and lines[index].strip() != "":
        return lines
    while index < len(lines) and lines[index].strip() == "":
        index += 1
    return lines[index:]


def extract_synopsis(text: Any) -> str:
    """Return the synopsis portion of a manga description.

    Only the known fallback sections emitted by keiyoushi's
    ``libDescription()`` are removed. Descriptions without those sections
    are returned unchanged (aside from surrounding whitespace).
    """
    if not text:
        return ""
    raw = str(text).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""
    lines = raw.split("\n")
    lines = _strip_trailing_metadata(lines)
    lines = _strip_leading_rating_stats(lines)
    return "\n".join(lines).strip()
