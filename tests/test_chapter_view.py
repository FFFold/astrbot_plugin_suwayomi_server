"""Unit tests for chapter grouping, line building and pagination (no network)."""
import time

from plugin_pkg.suwayomi.chapter_view import (
    UNNAMED_GROUP,
    fmt_upload_date,
    group_chapters,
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
