"""Chapter list presentation model: version grouping, lines, pagination.

Pure data: no network, no rendering. Shared by the plain-text list and the
T2I card renderer so both show the same versions, order and page splits.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .models import Chapter
from .service import fmt_chapter_num, sanitize_for_message

UNNAMED_GROUP = "未标注"

# One page is one card's worth of rows; 4-card cap matches the old delivery.
CHAPTER_PAGE_WEIGHT = 130
MAX_CARD_PAGES = 4


@dataclass
class ChapterGroup:
    name: str
    chapters: list[Chapter]
    latest_upload: int = 0


@dataclass
class ChapterLine:
    """One row of the chapter list: a version band, a ghost band or a chapter."""

    kind: str  # "group" | "ghost" | "line"
    text: str
    meta: str = ""
    chapter_id: int = 0
    group: str = ""


def group_chapters(chapters: list[Chapter]) -> list[ChapterGroup]:
    """Group chapters by scanlator, freshest version first.

    Blank/absent scanlators share the ``未标注`` group. Chapters inside a group
    keep the source's own order (``source_order`` ascending).
    """
    buckets: dict[str, list[Chapter]] = {}
    for chapter in chapters:
        name = sanitize_for_message(chapter.scanlator, limit=20) or UNNAMED_GROUP
        buckets.setdefault(name, []).append(chapter)

    groups: list[ChapterGroup] = []
    for name, items in buckets.items():
        items.sort(key=lambda chapter: chapter.source_order)
        groups.append(
            ChapterGroup(
                name=name,
                chapters=items,
                latest_upload=max((chapter.upload_date for chapter in items), default=0),
            )
        )

    # Upload dates may be missing on older rows; undated versions sink below
    # dated ones instead of sorting as 1970.
    groups.sort(
        key=lambda group: (
            -group.latest_upload,
            -max((chapter.source_order for chapter in group.chapters), default=0),
            group.name,
        )
    )
    return groups


def fmt_upload_date(ts: int) -> str:
    """Format a Suwayomi upload timestamp as MM-DD, or YYYY-MM-DD across years.

    Suwayomi returns epoch milliseconds, but fixtures and older rows may carry
    seconds. Anything unparseable or before 2001 returns "" so callers omit the
    date segment instead of printing 1970.
    """
    try:
        ts = int(ts or 0)
    except (TypeError, ValueError):
        return ""
    if ts >= 10**11:
        seconds = ts / 1000
    elif ts >= 10**9:
        seconds = float(ts)
    else:
        return ""
    local = time.localtime(seconds)
    if local.tm_year == time.localtime().tm_year:
        return time.strftime("%m-%d", local)
    return time.strftime("%Y-%m-%d", local)


def build_lines(groups: list[ChapterGroup]) -> list[ChapterLine]:
    """Flatten groups into display lines.

    A single version needs no band (the header already names the manga). A
    version band carries its chapter count and last-update date. Chapter rows
    always keep ``#N``; ``(ID:x)`` is added only when the exact same row text
    appears twice inside one version, since that is the only case where the
    name cannot tell two rows apart.
    """
    show_bands = len(groups) > 1
    lines: list[ChapterLine] = []

    for group in groups:
        if show_bands:
            meta = f"{len(group.chapters)} 话"
            date = fmt_upload_date(group.latest_upload)
            if date:
                meta += f" · 更新 {date}"
            lines.append(ChapterLine(kind="group", text=group.name, meta=meta, group=group.name))

        for chapter in group.chapters:
            number = fmt_chapter_num(chapter.chapter_number)
            name = sanitize_for_message(chapter.name, limit=80)
            text = f"#{number} {name}".strip() if name else f"#{number}"
            lines.append(
                ChapterLine(kind="line", text=text, chapter_id=chapter.id, group=group.name)
            )

    counts: dict[tuple[str, str], int] = {}
    for line in lines:
        if line.kind == "line":
            key = (line.group, line.text)
            counts[key] = counts.get(key, 0) + 1
    for line in lines:
        if line.kind == "line" and counts[(line.group, line.text)] > 1:
            line.meta = f"(ID:{line.chapter_id})"
    return lines
