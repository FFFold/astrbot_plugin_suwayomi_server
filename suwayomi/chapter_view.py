"""Chapter list presentation model: version grouping, lines, pagination.

Pure data: no network, no rendering. Shared by the plain-text list and the
T2I card renderer so both show the same versions, order and page splits.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

from .models import Chapter
from .service import fmt_chapter_num, sanitize_for_message

UNNAMED_GROUP = "未标注"

# One page is one card's worth of rows; 4-card cap matches the old delivery.
# 列首续标题在渲染阶段另计（每页至多 +2 权重），因此卡片可能略高于该预算。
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
        # Bucket on the sanitized full name so two versions sharing a prefix
        # are never merged; only the displayed band is shortened.
        key = sanitize_for_message(chapter.scanlator, limit=200)
        buckets.setdefault(key, []).append(chapter)

    groups: list[ChapterGroup] = []
    for key, items in buckets.items():
        items.sort(key=lambda chapter: chapter.source_order)
        groups.append(
            ChapterGroup(
                name=sanitize_for_message(key, limit=20) or UNNAMED_GROUP,
                chapters=items,
                latest_upload=max(
                    (_upload_ms(chapter.upload_date) for chapter in items), default=0
                ),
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


# Upper bound for a plausible upload timestamp: 9999-12-31. Anything above it
# is corrupt data, not a date worth rendering (Linux can format year 31,690,708).
_MAX_UPLOAD_MS = 253_402_300_799_999


def _upload_ms(ts: int) -> int:
    """Normalize a Suwayomi upload timestamp to epoch milliseconds (0 = unknown)."""
    try:
        value = int(ts or 0)
    except (TypeError, ValueError):
        return 0
    if value >= 10**11:
        return value if value <= _MAX_UPLOAD_MS else 0
    if value >= 10**9:
        ms = value * 1000
        return ms if ms <= _MAX_UPLOAD_MS else 0
    return 0


def fmt_upload_date(ts: int) -> str:
    """Format a Suwayomi upload timestamp as MM-DD, or YYYY-MM-DD across years.

    Suwayomi returns epoch milliseconds, but fixtures and older rows may carry
    seconds. Anything unparseable or out of range returns "" so callers omit the
    date segment instead of printing 1970 or crashing the whole list.
    """
    ms = _upload_ms(ts)
    if not ms:
        return ""
    try:
        local = time.localtime(ms / 1000)
        if local.tm_year == time.localtime().tm_year:
            return time.strftime("%m-%d", local)
        return time.strftime("%Y-%m-%d", local)
    except (OSError, OverflowError, ValueError):
        return ""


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


def line_weight(line: ChapterLine) -> float:
    """Render-height units: a version band and a two-line ID row cost more."""
    if line.kind == "group":
        return 1.7
    if line.kind == "ghost":
        return 1.0
    if line.kind == "line" and line.meta.startswith("(ID:"):
        return 1.7
    return 1.0


def _weight_of(lines: list[ChapterLine]) -> float:
    return sum(line_weight(line) for line in lines)


def _split_block(block: list[ChapterLine]) -> list[list[ChapterLine]]:
    """Split one oversized version into balanced pages, repeating its band."""
    head, rows = block[0], block[1:]
    if not rows:
        return [block]

    head_weight = line_weight(head)
    rows_weight = _weight_of(rows)
    # One max-weight row of slack keeps the balanced target safely inside the
    # budget: chunk <= target + 1.7 <= budget - band. This is a closed-form
    # page count, so it cannot loop forever however large the version is.
    capacity = max(CHAPTER_PAGE_WEIGHT - head_weight - 1.7, 1.0)
    pages_needed = max(1, math.ceil(rows_weight / capacity))
    target = rows_weight / pages_needed

    chunks: list[list[ChapterLine]] = []
    current: list[ChapterLine] = []
    weight = 0.0
    for row in rows:
        if current and len(chunks) < pages_needed - 1 and weight >= target:
            chunks.append(current)
            current, weight = [], 0.0
        current.append(row)
        weight += line_weight(row)
    if current:
        chunks.append(current)

    pages = []
    for index, chunk in enumerate(chunks):
        if index == 0:
            band = head
        else:
            band = ChapterLine(
                kind="group",
                text=f"{head.text}（续）",
                meta=head.meta,
                group=head.group,
            )
        pages.append([band] + chunk)
    return pages


def paginate(lines: list[ChapterLine]) -> list[list[ChapterLine]]:
    """Split lines into pages, keeping versions together where possible.

    A version that fits in the remaining budget is appended; one that does not
    fit but fits a whole page starts a new page; one larger than a page is split
    into balanced pages whose band is repeated with a ``（续）`` suffix.
    Single-version lists have no bands and are simply weight-chunked.
    """
    if not lines:
        return []

    if not any(line.kind == "group" for line in lines):
        pages: list[list[ChapterLine]] = []
        current: list[ChapterLine] = []
        weight = 0.0
        for line in lines:
            line_w = line_weight(line)
            if current and weight + line_w > CHAPTER_PAGE_WEIGHT:
                pages.append(current)
                current, weight = [], 0.0
            current.append(line)
            weight += line_w
        if current:
            pages.append(current)
        return pages

    blocks: list[list[ChapterLine]] = []
    for line in lines:
        if line.kind == "group" or not blocks:
            blocks.append([line])
        else:
            blocks[-1].append(line)

    pages = []
    current, weight = [], 0.0
    for block in blocks:
        block_weight = _weight_of(block)
        if current and weight + block_weight > CHAPTER_PAGE_WEIGHT:
            pages.append(current)
            current, weight = [], 0.0
        if block_weight <= CHAPTER_PAGE_WEIGHT:
            current.extend(block)
            weight += block_weight
        else:
            if current:
                pages.append(current)
                current, weight = [], 0.0
            pages.extend(_split_block(block))
    if current:
        pages.append(current)
    return pages


def fmt_text_line(line: ChapterLine) -> str:
    """Plain-text rendering of one line, without the leading page header."""
    if line.kind == "ghost":
        return f"▼ {line.text}（续）"
    if line.kind == "group":
        return f"▼ {line.text} · {line.meta}" if line.meta else f"▼ {line.text}"
    suffix = f" {line.meta}" if line.meta else ""
    return f"  {line.text}{suffix}"


def chunk_page(page: list[ChapterLine], limit: int = 1500) -> list[list[ChapterLine]]:
    """Split one page into chat messages, repeating version context."""
    if not page:
        return []

    chunks: list[list[ChapterLine]] = []
    current: list[ChapterLine] = []
    size = 0
    for line in page:
        cost = len(fmt_text_line(line)) + 1
        if current and size + cost > limit:
            chunks.append(current)
            current, size = [], 0
        current.append(line)
        size += cost
    if current:
        chunks.append(current)

    # Never leave a version band as the last line of a message.
    for index in range(len(chunks) - 1):
        while chunks[index] and chunks[index][-1].kind == "group":
            chunks[index + 1].insert(0, chunks[index].pop())

    # A message that continues a version restates it as a ghost band.
    for index in range(1, len(chunks)):
        if not chunks[index]:
            continue
        first = chunks[index][0]
        if first.kind not in ("group", "ghost") and first.group:
            chunks[index].insert(
                0, ChapterLine(kind="ghost", text=first.group, group=first.group)
            )
    return chunks
