"""Unit tests for stripping tachiyomix 1.7 fallback metadata from descriptions."""

import pytest

from plugin_pkg.suwayomi.description import extract_synopsis


SAMPLE_SYNOPSIS = (
    "自幼就极为怕生的濑野凑同学在升入高中后几天都没能交到朋友，"
    "并且从未见过邻座整日睡觉的猫实同学的面孔，"
    "一日放学后偶然之下他认识到了猫实同学与在学校完全不同的一面……"
    "这是否会成为二人交友的契机、亦或是恋爱的开端呢！？"
)


def test_extract_synopsis_strips_real_extension_fallback():
    raw = (
        "👁 808,601 · 🔖 11,087\n\n"
        f"{SAMPLE_SYNOPSIS}\n\n"
        "**Alternative Names:**\n"
        "- となりの猫と恋知らず\n"
        "- 不识邻座猫咪和恋爱情感"
    )
    assert extract_synopsis(raw) == SAMPLE_SYNOPSIS


def test_extract_synopsis_strips_rating_and_stats_header():
    raw = "★★★★✬ 8.6 (12)\n👁 120 · ♥ 45 · 🔖 7\n\nStory."
    assert extract_synopsis(raw) == "Story."


def test_extract_synopsis_strips_stats_only_header():
    assert extract_synopsis("👁 120\n\nStory.") == "Story."


def test_extract_synopsis_strips_extra_info_alt_titles_and_links():
    raw = (
        "Story.\n\n"
        "**Publisher:** Shueisha · **Year:** 2024\n\n"
        "**Alternative Names:**\n- Other\n\n"
        "**Links:**\n"
        "- [Official](https://example.com/a%20b)\n"
        "- [Store](https://example.com/store)"
    )
    assert extract_synopsis(raw) == "Story."


def test_extract_synopsis_strips_trailing_extra_info_only():
    assert extract_synopsis("Story.\n\n**Publisher:** Shueisha") == "Story."


@pytest.mark.parametrize(
    "raw",
    [
        "👁 120\n\n**Alternative Names:**\n- Other",
        "**Alternative Names:**\n- Other",
        "**Links:**\n- [Official](https://example.com)",
    ],
)
def test_extract_synopsis_metadata_only_yields_empty(raw):
    assert extract_synopsis(raw) == ""


def test_extract_synopsis_leaves_clean_description_unchanged():
    raw = "正常简介。\n\n第二段，包含 **重点** 内容。"
    assert extract_synopsis(raw) == raw


def test_extract_synopsis_is_idempotent():
    raw = (
        "👁 120 · 🔖 7\n\nStory.\n\n"
        "**Alternative Names:**\n- Other"
    )
    once = extract_synopsis(raw)
    assert once == "Story."
    assert extract_synopsis(once) == once


def test_extract_synopsis_handles_crlf():
    raw = "👁 120\r\n\r\nStory.\r\n\r\n**Alternative Names:**\r\n- Other"
    assert extract_synopsis(raw) == "Story."


def test_extract_synopsis_does_not_strip_non_leading_emoji_text():
    raw = "故事提到 👁 123 的梗。\n\n继续。"
    assert extract_synopsis(raw) == raw


def test_extract_synopsis_requires_header_boundary_before_stripping():
    raw = "👁 123\n故事首行"
    assert extract_synopsis(raw) == raw


@pytest.mark.parametrize("value", [None, "", "   "])
def test_extract_synopsis_empty_inputs(value):
    assert extract_synopsis(value) == ""
