"""Unit tests for chapter grouping, line building and pagination (no network)."""
import time

from plugin_pkg.suwayomi.chapter_view import (
    CHAPTER_PAGE_WEIGHT,
    UNNAMED_GROUP,
    ChapterLine,
    build_lines,
    chunk_page,
    fmt_text_line,
    fmt_upload_date,
    group_chapters,
    line_weight,
    paginate,
)
from plugin_pkg.suwayomi.models import Chapter


def _ch(cid, num, name, scanlator, order, upload=0):
    return Chapter(
        id=cid,
        url="",
        name=name,
        chapter_number=num,
        scanlator=scanlator,
        source_order=order,
        upload_date=upload,
    )


def test_group_chapters_orders_by_latest_upload_desc():
    chapters = [
        _ch(1, 1, "第1话", "连载", 1, 1_700_000_000_000),
        _ch(2, 1, "第1话", "其它汉化版", 2, 1_800_000_000_000),
    ]
    groups = group_chapters(chapters)
    assert [g.name for g in groups] == ["其它汉化版", "连载"]


def test_group_chapters_keeps_source_order_inside_group():
    chapters = [
        _ch(1, 2, "第2话", "连载", 5, 0),
        _ch(2, 1, "第1话", "连载", 2, 0),
    ]
    (group,) = group_chapters(chapters)
    assert [c.id for c in group.chapters] == [2, 1]


def test_group_chapters_buckets_blank_scanlator():
    groups = group_chapters([_ch(1, 1, "第1话", "  ", 1, 0)])
    assert groups[0].name == UNNAMED_GROUP


def test_group_chapters_sanitizes_scanlator():
    groups = group_chapters([_ch(1, 1, "第1话", "连\n载\x1b", 1, 0)])
    assert groups[0].name == "连 载"


def test_fmt_upload_date_accepts_ms_and_seconds():
    ts = 1_748_351_876  # 2025-05-27 UTC
    assert fmt_upload_date(ts) == fmt_upload_date(ts * 1000)


def test_fmt_upload_date_uses_year_only_when_different():
    now = time.time()
    assert fmt_upload_date(int(now * 1000)) == time.strftime(
        "%m-%d", time.localtime(now)
    )
    old = 1_600_000_000  # 2020
    assert fmt_upload_date(old * 1000) == time.strftime(
        "%Y-%m-%d", time.localtime(old)
    )


def test_fmt_upload_date_returns_empty_for_zero():
    assert fmt_upload_date(0) == ""


def test_build_lines_prefixes_every_chapter_with_number():
    lines = build_lines(group_chapters([_ch(1, 1, "第1话", "连载", 1, 0)]))
    assert lines[0].kind == "line"
    assert lines[0].text == "#1 第1话"


def test_build_lines_omits_group_header_for_single_version():
    lines = build_lines(group_chapters([_ch(1, 1, "第1话", "连载", 1, 0)]))
    assert [line.kind for line in lines] == ["line"]


def test_build_lines_group_meta_has_count_and_date():
    chapters = [
        _ch(1, 1, "第1话", "连载", 1, 1_748_351_876_000),
        _ch(2, 2, "第2话", "连载", 2, 1_748_351_876_000),
        _ch(3, 1, "第1话", "单行本", 3, 1_600_000_000_000),
    ]
    lines = build_lines(group_chapters(chapters))
    group = next(line for line in lines if line.kind == "group")
    assert group.text == "连载"
    assert group.meta.endswith("2 话 · 更新 " + fmt_upload_date(1_748_351_876_000))


def test_build_lines_adds_id_only_for_identical_rows_in_same_group():
    chapters = [
        _ch(10, 5, "第5话", "连载", 1, 0),
        _ch(11, 5, "第5话", "连载", 2, 0),
    ]
    lines = build_lines(group_chapters(chapters))
    assert [line.meta for line in lines] == ["(ID:10)", "(ID:11)"]


def test_build_lines_does_not_add_id_across_groups():
    chapters = [
        _ch(10, 5, "第5话", "连载", 1, 0),
        _ch(11, 5, "第5话", "其它汉化版", 2, 0),
    ]
    lines = [line for line in build_lines(group_chapters(chapters)) if line.kind == "line"]
    assert [line.text for line in lines] == ["#5 第5话", "#5 第5话"]
    assert all(line.meta == "" for line in lines)


def test_build_lines_ignores_suwayomi_download_flag():
    downloaded = Chapter(id=1, url="", name="第1话", chapter_number=1,
                         scanlator="连载", source_order=1, is_downloaded=True)
    fresh = _ch(2, 2, "第2话", "连载", 2, 0)
    lines = build_lines(group_chapters([downloaded, fresh]))
    assert [line.text for line in lines] == ["#1 第1话", "#2 第2话"]


def test_group_chapters_keeps_long_scanlator_names_separate():
    base = "一二三四五六七八九十一二三四五六七八九十一二三四五"
    chapters = [
        _ch(1, 1, "第1话", base + "甲", 1, 0),
        _ch(2, 1, "第1话", base + "乙", 2, 0),
    ]
    groups = group_chapters(chapters)
    assert len(groups) == 2


def test_group_chapters_normalizes_mixed_timestamp_units():
    chapters = [
        _ch(1, 1, "第1话", "秒版本", 1, 1_700_000_000),
        _ch(2, 1, "第1话", "毫秒版本", 2, 1_690_000_000_000),
    ]
    groups = group_chapters(chapters)
    assert [g.name for g in groups] == ["秒版本", "毫秒版本"]


def test_fmt_upload_date_survives_far_future_timestamp():
    assert fmt_upload_date(10**18) == ""


def test_paginate_id_heavy_group_stays_within_budget():
    lines = [ChapterLine(kind="group", text="连载", meta="", group="连载")] + [
        ChapterLine(kind="line", text=f"#{i}", meta="(ID:%d)" % i, chapter_id=i,
                    group="连载")
        for i in range(1, 601)
    ]
    pages = paginate(lines)
    assert len(pages) > 1
    assert all(
        sum(line_weight(line) for line in page) <= CHAPTER_PAGE_WEIGHT + 1e-9
        for page in pages
    )


def test_manga_106_shape_fits_one_page():
    lines = (
        _lines("连载", 95)
        + _lines("单行本", 10, 96)
        + _lines("其它汉化版", 12, 106)
        + _lines("番外篇", 1, 118)
    )
    assert len(paginate(lines)) == 1


def test_paginate_large_group_terminates_within_budget():
    lines = (
        [ChapterLine("group", "连载", "", group="连载")]
        + [
            ChapterLine("line", f"#{i}", "(ID:%d)" % i, i, "连载")
            for i in range(2500)
        ]
        + [
            ChapterLine("group", "单行本", "", group="单行本"),
            ChapterLine("line", "#1", "", 1, "单行本"),
        ]
    )
    pages = paginate(lines)
    assert len(pages) >= 34
    assert all(
        sum(line_weight(line) for line in page) <= CHAPTER_PAGE_WEIGHT + 1e-9
        for page in pages
    )


def _lines(group, n, start=1):
    return (
        [ChapterLine(kind="group", text=group, meta="", group=group)]
        + [
            ChapterLine(kind="line", text=f"#{i} 第{i}话", chapter_id=i, group=group)
            for i in range(start, start + n)
        ]
    )


def test_paginate_keeps_group_together_when_it_fits():
    pages = paginate(_lines("连载", 40) + _lines("单行本", 10, 41))
    assert len(pages) == 1
    assert pages[0][0].kind == "group"


def test_paginate_splits_oversized_group_evenly_with_continuation():
    pages = paginate(_lines("连载", 200))
    assert len(pages) == 2
    assert pages[1][0].kind == "group"
    assert pages[1][0].text == "连载（续）"
    sizes = [sum(1 for line in page if line.kind == "line") for page in pages]
    assert abs(sizes[0] - sizes[1]) <= 1
    assert [line.text for page in pages for line in page if line.kind == "line"] == [
        f"#{i} 第{i}话" for i in range(1, 201)
    ]


def test_paginate_never_ends_page_with_group_header():
    pages = paginate(_lines("连载", 200))
    assert all(page[-1].kind != "group" for page in pages)


def test_paginate_without_group_lines_fills_budget():
    lines = [ChapterLine("line", f"#{i} 第{i}话", "", i) for i in range(1, 301)]
    pages = paginate(lines)
    assert len(pages) == 3
    assert all(len(page) <= CHAPTER_PAGE_WEIGHT for page in pages)


def test_paginate_page_weight_within_budget():
    pages = paginate(_lines("连载", 200))
    for page in pages:
        assert sum(line_weight(line) for line in page) <= CHAPTER_PAGE_WEIGHT + 1e-9


def test_fmt_text_line_renders_group_and_chapter():
    assert (
        fmt_text_line(ChapterLine("group", "连载", "95 话 · 更新 11-28"))
        == "▼ 连载 · 95 话 · 更新 11-28"
    )
    assert fmt_text_line(ChapterLine("ghost", "连载")) == "▼ 连载（续）"
    assert fmt_text_line(ChapterLine("line", "#1 第1话")) == "  #1 第1话"
    assert fmt_text_line(ChapterLine("line", "#5", "(ID:9)")) == "  #5 (ID:9)"


def test_chunk_page_repeats_group_header_on_continuation():
    page = _lines("连载", 120)[:60]
    chunks = chunk_page(page, limit=120)
    assert len(chunks) > 1
    assert chunks[1][0].kind == "ghost"
    assert chunks[1][0].text == "连载"


def test_chunk_page_does_not_end_chunk_with_group_header():
    page = _lines("连载", 40) + _lines("单行本", 40, 41)
    chunks = chunk_page(page, limit=60)
    assert all(chunk[-1].kind != "group" for chunk in chunks)
