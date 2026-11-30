"""Chapter list presentation model: version grouping, lines, pagination.

Pure data: no network, no rendering. Shared by the plain-text list and the
T2I card renderer so both show the same versions, order and page splits.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .models import Chapter
from .service import sanitize_for_message

UNNAMED_GROUP = "未标注"

# One page is one card's worth of rows; 4-card cap matches the old delivery.
CHAPTER_PAGE_WEIGHT = 130
MAX_CARD_PAGES = 4


@dataclass
class ChapterGroup:
    name: str
    chapters: list[Chapter]
    latest_upload: int = 0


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
