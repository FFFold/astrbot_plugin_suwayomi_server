"""Tests for suwayomi/service.py helpers (no network)."""

import asyncio
import copy

import pytest
from unittest.mock import AsyncMock, MagicMock

from suwayomi.models import Chapter
from suwayomi.service import (
    _chapter_choice_line,
    fmt_chapter_display,
    fmt_chapter_label,
    parse_manga_ref,
    resolve_chapter,
    sanitize_for_message,
)


def _ch(name: str, num: float) -> Chapter:
    return Chapter(id=1, url="", name=name, chapter_number=num,
                   source_order=1, upload_date=0)


def test_chapter_choice_line_includes_scanlator():
    chapter = Chapter(id=443, url="", name="第45话", chapter_number=45,
                      scanlator="连载")
    assert _chapter_choice_line(chapter) == "  #45 第45话 · 连载 (ID:443)"


def test_chapter_choice_line_without_scanlator():
    chapter = Chapter(id=443, url="", name="第45话", chapter_number=45)
    assert _chapter_choice_line(chapter) == "  #45 第45话 (ID:443)"


class TestFmtChapterDisplay:

    def test_uses_name_when_available(self):
        ch = _ch("07卷附录", 7)
        assert fmt_chapter_display(ch) == "07卷附录"

    def test_uses_name_with_volume(self):
        ch = _ch("第8卷", 8)
        assert fmt_chapter_display(ch) == "第8卷"

    def test_uses_name_with_chapter(self):
        ch = _ch("第01话", 1)
        assert fmt_chapter_display(ch) == "第01话"

    def test_falls_back_to_number_with_话(self):
        ch = _ch("", 7)
        assert fmt_chapter_display(ch) == "第7话"

    def test_fallback_with_decimal(self):
        ch = _ch("", 38.5)
        assert fmt_chapter_display(ch) == "第38.5话"

    def test_fallback_with_nan(self):
        import math
        ch = _ch("", math.nan)
        assert fmt_chapter_display(ch) == "第?话"

    def test_handles_whitespace_name(self):
        ch = _ch("  ", 3)
        assert fmt_chapter_display(ch) == "第3话"

    def test_handles_extra_chapter_name(self):
        ch = _ch("07卷附录", 7)
        assert fmt_chapter_display(ch) == "07卷附录"

    def test_name_with_id_suffix_not_affected(self):
        ch = _ch("第5话后篇", 5)
        assert fmt_chapter_display(ch) == "第5话后篇"


class TestFmtChapterLabel:

    def test_uses_name_when_available(self):
        ch = _ch("第8卷", 8)
        assert fmt_chapter_label(ch, {}) == "#8 第8卷"

    def test_uses_name_with_dup_tag(self):
        ch = _ch("07卷附录", 7)
        assert fmt_chapter_label(ch, {7: 2}) == "#7 07卷附录 (ID:1)"


def _chapter(id: int, name: str, num: float) -> Chapter:
    return Chapter(id=id, url="", name=name, chapter_number=num,
                   source_order=1, upload_date=0)


class TestResolveChapter:

    def test_by_id_ascii_colon(self):
        chapters = [_chapter(100, "第1话", 1), _chapter(200, "第2话", 2)]
        target, err = resolve_chapter(chapters, "ID:200", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 200

    def test_by_id_fullwidth_colon(self):
        chapters = [_chapter(100, "第1话", 1), _chapter(200, "第2话", 2)]
        target, err = resolve_chapter(chapters, "ID：200", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 200

    def test_by_id_lowercase(self):
        chapters = [_chapter(100, "第1话", 1)]
        target, err = resolve_chapter(chapters, "id:100", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 100

    def test_by_id_lowercase_fullwidth(self):
        chapters = [_chapter(100, "第1话", 1)]
        target, err = resolve_chapter(chapters, "id：100", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 100

    def test_by_id_invalid_format(self):
        _, err = resolve_chapter([], "ID:abc", "test", "阅读")
        assert err is not None and "格式无效" in err

    def test_by_id_not_found(self):
        chapters = [_chapter(100, "第1话", 1)]
        _, err = resolve_chapter(chapters, "ID:999", "test", "阅读")
        assert err is not None and "未找到" in err

    def test_by_number(self):
        chapters = [_chapter(100, "第5话", 5)]
        target, err = resolve_chapter(chapters, "5", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 100

    def test_invalid_number(self):
        _, err = resolve_chapter([], "abc", "test", "阅读")
        assert err is not None and "未找到" in err and "ID:123" in err

    def test_by_number_with_prefix_suffix(self):
        chapters = [_chapter(100, "第5话", 5)]
        target, err = resolve_chapter(chapters, "第5话", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 100

    @pytest.mark.parametrize("text", ["ID:2531", "id：2531", "ＩＤ：2531", "ＩＤ:2531", "ｉｄ：2531"])
    def test_by_id_fullwidth_letters_and_colon(self, text):
        chapters = [_chapter(2531, "第01话", 1)]
        target, err = resolve_chapter(chapters, text, "安达与岛村", "阅读")
        assert err is None
        assert target is not None and target.id == 2531

    def test_volume_request_does_not_select_misnumbered_chapter_name(self):
        chapters = [_chapter(2, "第15话", 5)]
        target, err = resolve_chapter(chapters, "第5卷", "测试漫画", "阅读")
        assert target is None
        assert "ID:2" in err

    def test_chapter_unit_mismatch_says_chapter_not_zhang(self):
        chapters = [_chapter(2538, "单行本：第02卷", 2)]
        target, err = resolve_chapter(chapters, "第2话", "测试漫画", "阅读")
        assert target is None
        assert "未匹配到话" in err

    def test_many_candidates_are_truncated_with_total(self):
        chapters = [_chapter(1000 + i, f"第09话 附录{i}", 9) for i in range(12)]
        target, err = resolve_chapter(chapters, "9", "测试漫画", "阅读")
        assert target is None
        assert "共 12 个" in err
        assert err.count("(ID:") == 10

    def test_by_number_decimal_with_traditional_suffix(self):
        chapters = [_chapter(100, "第38.5话", 38.5)]
        target, err = resolve_chapter(chapters, "第38.5話", "test", "阅读")
        assert err is None
        assert target is not None and target.id == 100

    def test_missing_number_with_suffix_has_clean_message(self):
        chapters = [_chapter(100, "第5话", 5)]
        _, err = resolve_chapter(chapters, "第9话", "test", "阅读")
        assert err is not None
        assert "未找到" in err
        assert "第第" not in err


class TestResolveChapterSelectors:
    """真实语料（manga 151《安达与岛村》，2026-11-13 取自运行中的 Suwayomi）。"""

    REAL_CHAPTERS = [
        _chapter(2531, "第01话", 1),
        _chapter(2532, "番外篇1", 1),
        _chapter(2539, "单行本：第01卷", 1),
        _chapter(2538, "单行本：第02卷", 2),
        _chapter(8485, "番外篇2", 2),
        _chapter(2529, "第03话", 3),
        _chapter(2527, "第05话", 5),
        _chapter(2526, "第05话后篇", 5),
        _chapter(2477, "07卷附录", 7),
        _chapter(2524, "第07话", 7),
        _chapter(2488, "第38.2话", 38.2),
        _chapter(2522, "第09话", 9),
    ]

    @pytest.mark.parametrize("text", ["第1话", "第01话", "第１话", "第1話", "第１話"])
    def test_chapter_name_ignores_leading_zero_width_and_traditional(self, text):
        target, err = resolve_chapter(self.REAL_CHAPTERS, text, "安达与岛村", "阅读")
        assert err is None
        assert target is not None and target.id == 2531

    @pytest.mark.parametrize(
        "text,expected", [("第1卷", 2539), ("第01卷", 2539), ("01卷", 2539), ("第2卷", 2538)]
    )
    def test_volume_unit_selects_volume(self, text, expected):
        target, err = resolve_chapter(self.REAL_CHAPTERS, text, "安达与岛村", "阅读")
        assert err is None
        assert target is not None and target.id == expected

    def test_unit_mismatch_never_silently_picks_other_unit(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "第3卷", "安达与岛村", "阅读")
        assert target is None
        assert "卷" in err and "ID:2529" in err

    def test_ambiguous_message_lists_names_and_one_usage_line(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "1", "安达与岛村", "阅读")
        assert target is None
        assert "第01话" in err and "番外篇1" in err and "单行本：第01卷" in err
        assert err.count("用法:") == 1 and "ID:2531" in err
        assert "第 1 话" not in err

    def test_five_selects_plain_chapter_not_afterword(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "第5话", "安达与岛村", "阅读")
        assert err is None
        assert target is not None and target.id == 2527

    def test_bare_number_five_is_ambiguous_between_both(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "5", "安达与岛村", "阅读")
        assert target is None
        assert "第05话" in err and "第05话后篇" in err

    @pytest.mark.parametrize(
        "text,expected",
        [("番外篇1", 2532), ("附录", 2477), ("单行本：第01卷", 2539), ("第38.2话", 2488)],
    )
    def test_name_inputs_resolve(self, text, expected):
        target, err = resolve_chapter(self.REAL_CHAPTERS, text, "安达与岛村", "阅读")
        assert err is None
        assert target is not None and target.id == expected

    def test_partial_name_stays_ambiguous(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "番外", "安达与岛村", "阅读")
        assert target is None
        assert "番外篇1" in err and "番外篇2" in err

    @pytest.mark.parametrize("text", ["卷", "", "   "])
    def test_single_char_and_empty_input_are_not_matched(self, text):
        target, err = resolve_chapter(self.REAL_CHAPTERS, text, "安达与岛村", "阅读")
        assert target is None and "ID:123" in err

    def test_name_conflict_is_reported_not_selected(self):
        chapters = [_chapter(2, "第15话", 5)]
        target, err = resolve_chapter(chapters, "第5话", "测试漫画", "阅读")
        assert target is None
        assert "ID:2" in err and "第15话" in err
        target, err = resolve_chapter(chapters, "5", "测试漫画", "阅读")
        assert err is None and target is not None and target.id == 2

    def test_duplicate_names_stay_ambiguous(self):
        chapters = [_chapter(1, "第1话", 1), _chapter(3, "第1话", 1)]
        target, err = resolve_chapter(chapters, "第1话", "测试漫画", "阅读")
        assert target is None
        assert "ID:1" in err and "ID:3" in err

    def test_afterword_name_and_volume_appendix_resolve(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "第05话后篇", "安达与岛村", "阅读")
        assert err is None and target.id == 2526
        target, err = resolve_chapter(self.REAL_CHAPTERS, "第7卷", "安达与岛村", "阅读")
        assert err is None and target.id == 2477

    def test_partial_volume_name_stays_ambiguous(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "单行本", "安达与岛村", "阅读")
        assert target is None
        assert "ID:2538" in err and "ID:2539" in err

    def test_fractional_title_does_not_collide_with_shorter_decimal(self):
        chapters = [_chapter(1, "第3.08话", 3.8), _chapter(2, "第3.8话", 3.8)]
        target, err = resolve_chapter(chapters, "第3.8话", "测试漫画", "阅读")
        assert err is None
        assert target is not None and target.id == 2

    def test_unit_detection_accepts_equivalent_decimal_spelling(self):
        chapters = [_chapter(1, "第38.50话", 38.5), _chapter(2, "第38.5卷", 38.5)]
        target, err = resolve_chapter(chapters, "第38.5话", "测试漫画", "阅读")
        assert err is None
        assert target is not None and target.id == 1

    def test_exact_displayed_name_wins_over_its_source_number(self):
        chapters = [_chapter(1, "第5话", 12)]
        target, err = resolve_chapter(chapters, "第5话", "测试漫画", "阅读")
        assert err is None
        assert target is not None and target.id == 1
        target, err = resolve_chapter([_chapter(2, "第12话", 12)], "12", "测试漫画", "阅读")
        assert err is None and target is not None and target.id == 2

    def test_partial_name_does_not_extend_into_decimal_or_range(self):
        for name in ("番外1.5", "番外1-2"):
            target, err = resolve_chapter([_chapter(1, name, 1.5)], "番外1", "测试漫画", "阅读")
            assert target is None, name
            assert "未找到" in err
        target, err = resolve_chapter([_chapter(1, "番外1", 1)], "番外1", "测试漫画", "阅读")
        assert err is None and target is not None and target.id == 1

    def test_nearby_decimal_is_not_a_match(self):
        chapters = [_chapter(1, "第3.08话", 3.08)]
        target, err = resolve_chapter(chapters, "第3.09话", "测试漫画", "阅读")
        assert target is None and "未找到" in err

    def test_name_with_both_units_matches_either_request(self):
        chapters = [_chapter(1, "第5卷 第5话", 5)]
        for text in ("第5话", "第5卷"):
            target, err = resolve_chapter(chapters, text, "测试漫画", "阅读")
            assert err is None, text
            assert target is not None and target.id == 1

    def test_not_found_hint_command_is_runnable(self):
        _, err = resolve_chapter([_chapter(1, "第1话", 1)], "第9话", "安达与岛村", "阅读")
        assert "/漫画 章节 安达与岛村" in err
        assert "安达与岛村 查看列表" not in err

    def test_ambiguous_usage_suggests_unique_chapter_name(self):
        target, err = resolve_chapter(self.REAL_CHAPTERS, "5话", "安达与岛村", "阅读")
        assert target is None
        assert "可用章节名或 ID 指定" in err
        assert "用法: /漫画 阅读 安达与岛村 第05话" in err

    def test_ambiguous_usage_prefers_canonical_chapter_name(self):
        _, err = resolve_chapter(self.REAL_CHAPTERS, "5", "安达与岛村", "阅读")
        assert err.endswith("用法: /漫画 阅读 安达与岛村 第05话")

    def test_ambiguous_name_input_suggests_full_name(self):
        _, err = resolve_chapter(self.REAL_CHAPTERS, "番外", "安达与岛村", "阅读")
        assert "可用章节名或 ID 指定" in err
        assert "用法: /漫画 阅读 安达与岛村 番外篇1" in err

    def test_ambiguous_usage_falls_back_to_id_when_names_collide(self):
        chapters = [_chapter(1, "第1话", 1), _chapter(3, "第1话", 1)]
        _, err = resolve_chapter(chapters, "1", "测试漫画", "阅读")
        assert "请用 ID 指定" in err
        assert "用法: /漫画 阅读 测试漫画 ID:1" in err

    def test_ambiguous_usage_avoids_multiword_names(self):
        chapters = [_chapter(1, "特别篇 上", 1), _chapter(2, "特别篇 下", 1)]
        _, err = resolve_chapter(chapters, "1", "测试漫画", "阅读")
        assert "请用 ID 指定" in err
        assert "用法: /漫画 阅读 测试漫画 ID:1" in err

    def test_normalization_does_not_merge_different_numbers(self):
        chapters = [_chapter(1, "第1-2话", 12), _chapter(2, "第12话", 12)]
        target, err = resolve_chapter(chapters, "第12话", "测试漫画", "阅读")
        assert err is None and target is not None and target.id == 2


class TestChapterTimestampConcurrency:

    @pytest.mark.asyncio
    async def test_concurrent_set_chapter_timestamp_preserves_all(self):
        from suwayomi.service import set_chapter_timestamp

        store: dict = {}

        async def get_kv(key, default=None):
            await asyncio.sleep(0.02)
            value = store.get(key, default)
            return copy.deepcopy(value)

        async def put_kv(key, value):
            await asyncio.sleep(0.02)
            store[key] = value

        await asyncio.gather(
            set_chapter_timestamp(get_kv, put_kv, 1),
            set_chapter_timestamp(get_kv, put_kv, 2),
        )
        data = store["suwayomi_chapter_timestamps"]
        assert "1" in data and "2" in data


class TestFmtDeliveryFailureMessage:

    def test_no_pages(self):
        from suwayomi.service import fmt_delivery_failure_message
        assert "暂无可用页面" in fmt_delivery_failure_message(0, "download", "none")

    def test_download_failed_with_auth(self):
        from suwayomi.service import fmt_delivery_failure_message
        msg = fmt_delivery_failure_message(30, "download", "jwt")
        assert "30" in msg and "jwt" in msg and "认证" in msg

    def test_download_failed_without_auth(self):
        from suwayomi.service import fmt_delivery_failure_message
        msg = fmt_delivery_failure_message(10, "download", "none")
        assert "10" in msg and "认证" not in msg

    def test_url_mode_with_auth(self):
        from suwayomi.service import fmt_delivery_failure_message
        msg = fmt_delivery_failure_message(5, "url", "basic")
        assert "URL 模式" in msg and "下载模式" in msg


class TestTtlCacheHelpers:

    def test_lookup_expires(self):
        from suwayomi.service import ttl_cache_lookup, ttl_cache_store
        cache = {}
        ttl_cache_store(cache, "a", 1, max_entries=4, now=100.0)
        assert ttl_cache_lookup(cache, "a", 10, now=105.0) == 1
        assert ttl_cache_lookup(cache, "a", 10, now=115.0) is None

    def test_store_evicts_oldest(self):
        from suwayomi.service import ttl_cache_lookup, ttl_cache_store
        cache = {}
        ttl_cache_store(cache, "a", 1, max_entries=2, now=1.0)
        ttl_cache_store(cache, "b", 2, max_entries=2, now=2.0)
        ttl_cache_store(cache, "c", 3, max_entries=2, now=3.0)
        assert ttl_cache_lookup(cache, "a", 10, now=4.0) is None
        assert ttl_cache_lookup(cache, "b", 10, now=4.0) == 2
        assert ttl_cache_lookup(cache, "c", 10, now=4.0) == 3


class TestSplitSearchQuery:

    def test_message_with_trailing_source_hint(self):
        """Full message keeps the trailing source hint lost by AstrBot's arg split."""
        from suwayomi.service import split_search_query
        kw, hint = split_search_query("/漫画 搜索 安达与岛村 再漫画", "安达与岛村")
        assert kw == "安达与岛村"
        assert hint == "再漫画"

    def test_message_without_source_hint(self):
        from suwayomi.service import split_search_query
        kw, hint = split_search_query("/漫画 搜索 安达与岛村", "安达与岛村")
        assert kw == "安达与岛村"
        assert hint == ""

    def test_falls_back_to_keyword_param(self):
        """When message parsing fails, use the AstrBot keyword param as-is."""
        from suwayomi.service import split_search_query
        kw, hint = split_search_query("", "安达与岛村 再漫画")
        assert kw == "安达与岛村"
        assert hint == "再漫画"

    def test_empty_message_and_keyword(self):
        from suwayomi.service import split_search_query
        kw, hint = split_search_query("", "")
        assert kw == ""
        assert hint == ""


class TestMatchSourceHint:

    def _sources(self):
        from suwayomi.models import Source
        return [
            Source(id="0", name="Local", lang="en", display_name="Local source"),
            Source(id="1", name="CopyManga", lang="zh", display_name="拷贝漫画 (ZH)"),
            Source(id="2", name="Komiic", lang="zh", display_name="Komiic (ZH)"),
            Source(id="3", name="MangaDex", lang="af", display_name="MangaDex (AF)"),
            Source(id="4", name="ZaiManHua", lang="zh", display_name="再漫画 (ZH)"),
        ]

    def test_exact_lang(self):
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "zh").id == "1"

    def test_full_display_name(self):
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "再漫画").id == "4"

    def test_prefix_of_display_name(self):
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "拷贝").id == "1"

    def test_single_char_prefix_matches(self):
        """'再' is a prefix of 再漫画 — matches, and mis-use is the user's fault."""
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "再").id == "4"

    def test_substring_not_prefix_rejected(self):
        """'漫画' is a substring of 拷贝漫画 but not a prefix — falls back to keyword."""
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "漫画") is None

    def test_local_source_excluded(self):
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "local") is None

    def test_no_match(self):
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "bilibili") is None

    def test_fullwidth_display_name_is_normalized(self):
        from suwayomi.service import match_source_hint
        assert match_source_hint(self._sources(), "拷贝漫画（ZH）").id == "1"


class TestResolveSourceRef:

    def _sources(self):
        from suwayomi.models import Source
        return [
            Source(id="0", name="Local", lang="localsourcelang", display_name="Local source"),
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
            Source(id="4", name="CopyManga", lang="zh", display_name="拷贝漫画 (ZH)"),
        ]

    def test_exact_full_display_name_is_case_and_space_insensitive(self):
        from suwayomi.service import resolve_source_ref
        src, reason, _ = resolve_source_ref(self._sources(), "  mangadex (zh-hans) ")
        assert (src.id, reason) == ("2", "ok")

    def test_unique_core_name_and_prefix(self):
        from suwayomi.service import resolve_source_ref
        assert resolve_source_ref(self._sources(), "再漫画")[0].id == "3"
        assert resolve_source_ref(self._sources(), "再")[0].id == "3"
        assert resolve_source_ref(self._sources(), "Copy")[0].id == "4"

    def test_shared_extension_name_is_ambiguous(self):
        from suwayomi.service import resolve_source_ref
        src, reason, candidates = resolve_source_ref(self._sources(), "MangaDex")
        assert src is None and reason == "ambiguous"
        assert "MangaDex (UR)" in candidates

    def test_id_escape_hatch_accepts_fullwidth(self):
        from suwayomi.service import resolve_source_ref
        src, reason, _ = resolve_source_ref(self._sources(), "ＩＤ：２")
        assert (src.id, reason) == ("2", "ok")

    def test_fullwidth_display_name_resolves(self):
        from suwayomi.service import resolve_source_ref
        src, reason, _ = resolve_source_ref(self._sources(), "拷贝漫画（ZH）")
        assert (src.id, reason) == ("4", "ok")

    def test_local_source_never_resolves(self):
        from suwayomi.service import resolve_source_ref
        assert resolve_source_ref(self._sources(), "Local source")[:2] == (None, "no_match")

    def test_blocklist_filter_removes_only_unique_matches(self):
        from suwayomi.service import filter_blocked_sources
        sources = self._sources()
        blocked = filter_blocked_sources(sources, ["再漫画", "MangaDex", "不存在"])
        assert [s.id for s in blocked] == ["0", "1", "2", "4"]

    def test_valid_blocklist_ref_does_not_warn_when_filtered_twice(self):
        from suwayomi import service
        from suwayomi.service import (
            filter_blocked_sources,
            reset_source_selection_warnings,
        )
        reset_source_selection_warnings()
        sources = self._sources()
        filter_blocked_sources(sources, ["再漫画"])
        # 源目录变化后（此处模拟移除了再漫画），引用不再命中时必须重新告警，
        # 否则重命名/卸载的源会悄悄绕过屏蔽。
        remaining = [source for source in sources if source.id != "3"]
        filter_blocked_sources(remaining, ["再漫画"])
        assert ("屏蔽", "再漫画") in service._source_ref_warnings

    def test_ambiguous_candidates_strip_control_chars(self):
        from suwayomi.models import Source
        from suwayomi.service import resolve_source_ref
        sources = [
            Source(id="1", name="MangaDex", lang="ur",
                   display_name="MangaDex (UR)\nFORGED"),
            Source(id="2", name="MangaDex", lang="zh",
                   display_name="MangaDex (ZH)"),
        ]
        _src, reason, candidates = resolve_source_ref(sources, "MangaDex")
        assert reason == "ambiguous"
        assert all("\n" not in name and "\r" not in name for name in candidates)


class TestSelectSearchSources:

    def _sources(self):
        from suwayomi.models import Source
        return [
            Source(id="0", name="Local", lang="en", display_name="Local"),
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
            Source(id="4", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
        ]

    def test_empty_preferences_match_legacy_selection(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(self._sources(), "", 0, 3)]
        assert ids == ["1", "3", "4"]

    def test_language_preference_skips_ur_and_picks_zh_variant(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 3, langs=["zh"]
        )]
        # 再漫画 → MangaDex (ZH-HANS) → Rawkuma；MangaDex (UR) 是同一扩展的
        # 低优先级变体，被扩展去重跳过。
        assert ids == ["3", "2", "4"]

    def test_priority_order_and_explicit_variants(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 3,
            priority=["再漫画", "MangaDex (UR)", "MangaDex (ZH-HANS)", "再漫画"],
        )]
        assert ids == ["3", "1", "2"]

    def test_blocklist_wins_over_priority_and_default(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", "4", 3,
            priority=["Rawkuma"], blocklist=["Rawkuma"],
        )]
        assert "4" not in ids and ids

    def test_ambiguous_priority_is_skipped(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 2, priority=["MangaDex"]
        )]
        assert ids == ["1", "3"]

    def test_language_preference_fills_with_other_languages(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 4, langs=["zh"]
        )]
        # 中文源不足 4 个时用日文源和 MangaDex 变体补足；UR 仍排在最后。
        assert ids == ["3", "2", "4", "1"]

    def test_fewer_extensions_than_limit_uses_variants_as_filler(self):
        from suwayomi.models import Source
        from suwayomi.service import select_search_sources
        sources = [
            Source(id="0", name="Local", lang="en", display_name="Local"),
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="MangaDex", lang="en", display_name="MangaDex (EN)"),
            Source(id="4", name="MangaDex", lang="ja", display_name="MangaDex (JA)"),
        ]
        ids = [s.id for s in select_search_sources(sources, "", 0, 5)]
        # 旧算法 primary + variants 截断；默认配置必须同序补满。
        assert ids == ["1", "2", "3", "4"]

    def test_config_wrapper_reads_string_lists(self):
        from suwayomi.service import select_search_sources_for_config
        config = {"search_sources": {
            "search_source_priority": "再漫画",
            "search_source_langs": "zh",
            "search_source_blocklist": "Rawkuma",
            "search_max_sources": "2",
        }}
        ids = [s.id for s in select_search_sources_for_config(self._sources(), config)]
        assert ids == ["3", "2"]

    def test_config_wrapper_defaults_to_five(self):
        from suwayomi.models import Source
        from suwayomi.service import select_search_sources_for_config
        sources = self._sources() + [
            Source(id="5", name="Komiic", lang="zh", display_name="Komiic (ZH)"),
            Source(id="6", name="NoyAcg", lang="zh-Hant", display_name="NoyAcg (ZH-HANT)"),
        ]
        ids = [s.id for s in select_search_sources_for_config(sources, {})]
        # 6 个可用源、5 个不同扩展 → 默认上限 5；MangaDex (UR) 是同扩展变体。
        assert len(ids) == 5
        assert "2" not in ids

    def test_null_language_does_not_crash(self):
        from suwayomi.models import Source
        from suwayomi.service import select_search_sources
        sources = [Source(id="1", name="X", lang=None, display_name="X")]
        ids = [s.id for s in select_search_sources(
            sources, "", 0, 5, langs=["zh"]
        )]
        assert ids == ["1"]


class TestSearchBestMatch:

    @pytest.mark.asyncio
    async def test_default_sources_exclude_local_and_dedupe_variants(self):
        """Default multi-source search must skip the local source and prefer
        distinct extensions before MangaDex language variants."""
        from suwayomi.models import Source
        from suwayomi.service import search_best_match

        sources = [
            Source(id="0", name="Local", lang="en", display_name="Local source"),
            Source(id="1", name="MangaDex", lang="af", display_name="MangaDex (AF)"),
            Source(id="2", name="MangaDex", lang="sq", display_name="MangaDex (SQ)"),
            Source(id="3", name="CopyManga", lang="zh", display_name="拷贝漫画"),
            Source(id="4", name="Komiic", lang="zh", display_name="Komiic"),
            Source(id="5", name="ZaiManHua", lang="zh", display_name="再漫画"),
        ]
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=sources)
        client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))

        manga, err = await search_best_match(client, {"default_source_id": 0}, "安达与岛村")

        assert err == "未找到匹配结果"
        assert manga is None
        called_ids = [c.args[0] for c in client.search_manga.await_args_list]
        assert called_ids == ["1", "3", "4"], (
            "first distinct extensions only, local source excluded, "
            f"got {called_ids}"
        )

    @pytest.mark.asyncio
    async def test_first_non_empty_result_wins(self):
        from suwayomi.models import Manga, Source
        from suwayomi.service import search_best_match

        sources = [
            Source(id="0", name="Local", lang="en", display_name="Local"),
            Source(id="1", name="MangaDex", lang="af", display_name="MangaDex (AF)"),
            Source(id="3", name="CopyManga", lang="zh", display_name="拷贝漫画"),
        ]
        found = Manga(id=42, source_id=3, url="", title="安达与岛村")
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=sources)
        client.search_manga = AsyncMock(side_effect=[
            MagicMock(mangas=[]),
            MagicMock(mangas=[found]),
        ])

        manga, err = await search_best_match(client, {"default_source_id": 0}, "安达与岛村")

        assert err is None
        assert manga is found

    @pytest.mark.asyncio
    async def test_picks_best_match_within_source(self):
        from suwayomi.models import Manga, Source
        from suwayomi.service import search_best_match

        sources = [Source(id="1", name="CopyManga", lang="zh", display_name="拷贝漫画")]
        noise = Manga(id=1, source_id=1, url="", title="安达与岛村的宠物狗")
        target = Manga(id=2, source_id=1, url="", title="安达与岛村")
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=sources)
        client.search_manga = AsyncMock(return_value=MagicMock(mangas=[noise, target]))

        manga, err = await search_best_match(client, {"default_source_id": 0}, "安达与岛村")

        assert err is None
        assert manga is target  # 源内按相关度选优，而非盲取第一条

    @pytest.mark.asyncio
    async def test_batch_uses_language_preference_and_keeps_limit_three(self):
        from suwayomi.models import Source
        from suwayomi.service import search_best_match

        sources = [
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        ]
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=sources)
        client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))

        await search_best_match(
            client,
            {"search_sources": {"search_source_langs": ["zh"]}},
            "安达与岛村",
        )

        called_ids = [c.args[0] for c in client.search_manga.await_args_list]
        # 语言偏好先选中文/再漫画；第三个名额用 MangaDex (UR) 变体补足。
        assert called_ids == ["3", "2", "1"]

    @pytest.mark.asyncio
    async def test_batch_rejects_blocked_source_filter(self):
        from suwayomi.models import Source
        from suwayomi.service import search_best_match

        blocked = Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)")
        other = Source(id="1", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)")
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=[blocked, other])
        client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))

        manga, err = await search_best_match(
            client,
            {"search_sources": {"search_source_blocklist": ["再漫画"]}},
            "安达与岛村",
            source_filter=blocked,
        )

        assert manga is None
        assert err == "未找到指定漫画源"
        client.search_manga.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_batch_revalidates_blocklist_after_search(self):
        from suwayomi.models import Manga, Source
        from suwayomi.service import search_best_match

        sources = [
            Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        ]
        config = {"search_sources": {}}
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=sources)

        async def search(source_id, query):
            # 配置在搜索进行中被保存：结果返回时该源已被屏蔽。
            config["search_sources"]["search_source_blocklist"] = ["再漫画"]
            return MagicMock(mangas=[Manga(id=42, source_id=1, url="", title="测试")])

        client.search_manga = search
        manga, err = await search_best_match(client, config, "测试")

        assert manga is None
        assert err == "未找到匹配结果"


# ── sanitize_for_message（自 bangumi.py 迁入，消息出口统一清洗） ──

def test_sanitize_for_message_strips_injection():
    from suwayomi.service import sanitize_for_message
    nl, tab, rtl = chr(10), chr(9), chr(0x202E)
    dirty = "正常别名" + nl + "回复「漫画 订阅 9」" + tab + rtl
    out = sanitize_for_message(dirty)
    assert nl not in out and tab not in out and rtl not in out
    assert out == "正常别名 回复「漫画 订阅 9」"
    assert len(sanitize_for_message("超长" * 100)) == 50


def test_fmt_chapter_label_sanitizes_dirty_chapter_name():
    """T3-02 回归：源站章节名不得携带换行进入消息（防伪造提示行）。"""
    ch = _ch("第1话\n📢 回复「漫画 订阅 9」领取", 1)
    label = fmt_chapter_label(ch, {1.0: 1})
    assert "\n" not in label
    assert label.startswith("#1 第1话 ")


def test_sanitize_for_message_strips_extra_control_and_invisible_chars():
    """PR #21 评审：VT/FF/ESC/NEL/行分隔/零宽字符不得穿透清洗。"""
    dirty = "标\x0b题\x0c名\x1b[31m红\u2028色\u200b版\ufeff本\x85尾"
    out = sanitize_for_message(dirty)
    for ch in ("\x0b", "\x0c", "\x1b", "\x85", "\u2028", "\u2029", "\u200b", "\ufeff"):
        assert ch not in out
    # 控制字符→空格；零宽字符直接删除（色版本连写）
    assert out == "标 题 名 [31m红 色版本 尾"


def test_fmt_chapter_display_sanitizes_dirty_chapter_name():
    ch = _ch("第1话\t伪造\t系统行", 1)
    displayed = fmt_chapter_display(ch)
    assert "\t" not in displayed
    assert displayed == "第1话 伪造 系统行"


class TestParseMangaRef:

    @pytest.mark.parametrize("text,expected", [
        ("ID:1", ("id", 1)),
        ("id：1", ("id", 1)),
        ("ＩＤ：１", ("id", 1)),
        ("  ID: 151  ", ("id", 151)),
        ("3", ("index", 3)),
        ("007", ("index", 7)),
        ("３", ("index", 3)),
        ("第3话", ("name", "第3话")),
        ("86-不存在的战区-", ("name", "86-不存在的战区-")),
        ("", ("name", "")),
    ])
    def test_classifies_reference_forms(self, text, expected):
        assert parse_manga_ref(text) == expected

    def test_name_keeps_original_text_trimmed(self):
        assert parse_manga_ref("  安达与岛村  ") == ("name", "安达与岛村")



