from __future__ import annotations

import asyncio
import math
import re
import time
import unicodedata
from typing import TYPE_CHECKING, Any, Callable

import opencc

from astrbot.api import logger

from . import PLUGIN_NAME
from .config import config_str_list, get_config_value
from .client import MangaNotFoundError, SuwayomiError
from .models import Chapter, Manga, Source
from .ranking import looks_truncated, rank_items

if TYPE_CHECKING:
    from ..utils.subscription import SubscriptionManager
    from .client import SuwayomiClient

_PLUGIN_NAME = PLUGIN_NAME

_t2s = opencc.OpenCC("t2s")

STATUS_EMOJI: dict[str, str] = {
    "ONGOING": "连载中",
    "COMPLETED": "已完结",
    "LICENSED": "已授权",
    "PUBLISHING_FINISHED": "已完结",
    "CANCELLED": "已停刊",
    "ON_HIATUS": "休刊中",
    "UNKNOWN": "未知",
}

KV_CHAPTER_TS = "suwayomi_chapter_timestamps"

_ts_lock = asyncio.Lock()

_CHAPTER_UNIT_MARKS = "话話章回集"
_VOLUME_UNIT_MARKS = "卷冊册"
_ALL_UNIT_MARKS = _CHAPTER_UNIT_MARKS + _VOLUME_UNIT_MARKS

_CHAPTER_NUM_SUFFIX_RE = re.compile(rf"[{_ALL_UNIT_MARKS}]$")
# 只删装饰性分隔符，保留 "." 与 "-"：否则 "第3.8话"/"第38话"、"第1-2话"/"第12话" 会互相粘连
_NAME_SEPARATOR_RE = re.compile(r"[\s:：·・、,，。~()\[\]【】{}!?！？\"'“”‘’#*_]+")
_LEADING_ZERO_RE = re.compile(r"(?<![\d.])0+(?=\d)")
_DIGIT_RUN_RE = re.compile(r"\d+(?:\.\d+)?")
_BARE_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_UNIT_NUMBER_RE = re.compile(rf"(?<!\d)(\d+(?:\.\d+)?)([{_ALL_UNIT_MARKS}])")
_NUMBER_EPS = 1e-6


def parse_chapter_number_text(text: str) -> float | None:
    """Parse user input like '5', '第5话', '第38.5話', '第01卷' into a chapter number."""
    cleaned = unicodedata.normalize("NFKC", str(text or "")).strip()
    if cleaned.startswith("#"):
        cleaned = cleaned[1:].strip()
    if cleaned.startswith("第"):
        cleaned = cleaned[1:].strip()
    cleaned = _CHAPTER_NUM_SUFFIX_RE.sub("", cleaned).strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def chapter_name_key(text: str) -> str:
    """Normalize a chapter name or user input into a comparison key.

    NFKC (full-width -> ASCII) -> t2s (traditional -> simplified) -> casefold ->
    drop decorative separators -> strip leading zeros from digit runs.
    Leading-zero stripping lets "第1话" match "第01话"; "." and "-" survive so
    different numbers never collapse into one another.
    """
    cleaned = unicodedata.normalize("NFKC", str(text or ""))
    cleaned = normalize_zh(cleaned).casefold()
    cleaned = _NAME_SEPARATOR_RE.sub("", cleaned)
    return _LEADING_ZERO_RE.sub("", cleaned)


def _digit_runs(key: str) -> tuple[str, ...]:
    return tuple(_DIGIT_RUN_RE.findall(key))


def _name_key_matches(chapter: Chapter, key: str) -> bool:
    name_key = chapter_name_key(chapter.name)
    return name_key == key and _digit_runs(name_key) == _digit_runs(key)


def _units_after_number(key: str, num: float) -> set[str]:
    """Return the units right after this number in `key`: "chapter" and/or "volume".

    Numbers are compared by value, so "38.50话" still marks chapter 38.5. Only
    an immediately adjacent unit counts: "07卷附录" is a volume for 7, while
    "第15话" is not a chapter for 5 (no digit lookbehind would misread it).
    A title like "第5卷 第5话" carries both units and matches either request.
    """
    try:
        target = float(num)
    except (TypeError, ValueError):
        return set()
    if math.isnan(target) or math.isinf(target):
        return set()
    units: set[str] = set()
    for value, mark in _UNIT_NUMBER_RE.findall(key):
        if abs(float(value) - target) < _NUMBER_EPS:
            units.add("chapter" if mark in _CHAPTER_UNIT_MARKS else "volume")
    return units


def _chapter_name_units(chapter: Chapter, num: float) -> set[str]:
    return _units_after_number(chapter_name_key(chapter.name), num)


def _name_has_other_number(chapter: Chapter, num: float, unit: str) -> bool:
    """True when the name spells a *different* number with the same unit.

    Catches sources that renumber chapters: chapterNumber 5 but the name says
    "第15话"; a bare "5" still works, "第5话" asks for confirmation instead of
    silently reading the wrong chapter.
    """
    marks = _CHAPTER_UNIT_MARKS if unit == "chapter" else _VOLUME_UNIT_MARKS
    found = re.findall(rf"(?<!\d)(\d+(?:\.\d+)?)[{marks}]", chapter_name_key(chapter.name))
    if not found:
        return False
    return all(abs(float(value) - num) >= _NUMBER_EPS for value in found)


def _substring_pattern(key: str) -> re.Pattern[str]:
    prefix = r"(?<![\d.\-]\d)(?<!\d)" if key[:1].isdigit() else ""
    suffix = r"(?!\d)(?![.\-]\d)" if key[-1:].isdigit() else ""
    return re.compile(prefix + re.escape(key) + suffix)


def match_chapters(chapters: list[Chapter], text: str) -> tuple[list[Chapter], str]:
    """Resolve user input to candidate chapters.

    Returns (candidates, kind) where kind is one of "matched", "ambiguous",
    "unit_mismatch", "name_conflict" or "not_found". Never picks silently when
    more than one chapter fits.
    """
    raw = unicodedata.normalize("NFKC", str(text or "")).strip()
    if not raw:
        return [], "not_found"
    key = chapter_name_key(raw)
    if not key:
        return [], "not_found"

    # A displayed name beats its own source number: a chapter titled "第5话"
    # stays selectable even when the source numbers it 12. Bare numbers ("5")
    # still mean the #N column, so they skip this step.
    if not _BARE_NUMBER_RE.fullmatch(key):
        exact = [ch for ch in chapters if _name_key_matches(ch, key)]
        if len(exact) == 1:
            return exact, "matched"
        if exact:
            return exact, "ambiguous"

    number = parse_chapter_number_text(raw)
    if number is not None:
        candidates = find_chapters_by_num(chapters, number)
        if not candidates:
            return [], "not_found"
        unit = _units_after_number(key, number)
        guard_other_unit = False
        if unit:
            preferred = [ch for ch in candidates if _chapter_name_units(ch, number) & unit]
            if preferred:
                candidates = preferred
            elif any(_chapter_name_units(ch, number) for ch in candidates):
                return candidates, "unit_mismatch"
            else:
                guard_other_unit = True
        exact = [ch for ch in candidates if _name_key_matches(ch, key)]
        if len(exact) == 1:
            return exact, "matched"
        if len(candidates) == 1:
            chapter = candidates[0]
            conflict = any(_name_has_other_number(chapter, number, u) for u in unit)
            if guard_other_unit:
                other_units = {"chapter", "volume"} - unit
                conflict = conflict or any(
                    _name_has_other_number(chapter, number, u) for u in other_units
                )
            if conflict:
                return candidates, "name_conflict"
            return candidates, "matched"
        return candidates, "ambiguous"

    if len(key) >= 2:
        pattern = _substring_pattern(key)
        contained = [ch for ch in chapters if pattern.search(chapter_name_key(ch.name))]
        if len(contained) == 1:
            return contained, "matched"
        if contained:
            return contained, "ambiguous"
    return [], "not_found"



def normalize_zh(text: str) -> str:
    return _t2s.convert(text)


def fmt_chapter_num(num: float) -> int | float | str:
    try:
        if math.isnan(num) or math.isinf(num):
            return "?"
        return int(num) if num == int(num) else num
    except (ValueError, OverflowError):
        return "?"


# 控制字符/行分隔符/RTL 方向控制符 → 替换为空格；再加零宽字符（ZWSP/BOM）删除
_CONTROL_CHARS_RE = re.compile(
    "[\r\n\t\x0b\x0c\x1b\x85\u2028\u2029"
    + chr(0x202A) + "-" + chr(0x202E)
    + chr(0x2066) + "-" + chr(0x2069) + "]+"
)
_INVISIBLE_CHARS_RE = re.compile("[\u200b\ufeff]+")


def sanitize_for_message(text: str, limit: int = 50) -> str:
    """第三方文本（源站标题/章节名/来源名、Bangumi 别名）进入消息前的最小清洗。

    剥离换行/制表/垂直制表/换页/ESC/NEL/行分隔/RTL 控制符（防止伪造
    系统提示行与终端转义序列），删除零宽空格与 BOM，限长防爆屏。
    """
    cleaned = _CONTROL_CHARS_RE.sub(" ", str(text or ""))
    cleaned = _INVISIBLE_CHARS_RE.sub("", cleaned)
    return cleaned.strip()[:limit]


def fmt_chapter_display(ch: Chapter) -> str:
    """Return the human-readable chapter name for display in messages.
    Uses chapter.name if non-empty, otherwise falls back to 第X话.
    """
    name = (ch.name or "").strip()
    if name:
        return sanitize_for_message(name, limit=80)
    return f"第{fmt_chapter_num(ch.chapter_number)}话"


def fmt_chapter_label(ch: Chapter, num_counts: dict[float, int]) -> str:
    num = fmt_chapter_num(ch.chapter_number)
    dup_tag = f" (ID:{ch.id})" if num_counts.get(ch.chapter_number, 0) > 1 else ""
    if ch.name:
        return f"#{num} {sanitize_for_message(ch.name, limit=80)}{dup_tag}"
    return f"#{num}{dup_tag}"


def fmt_delivery_failure_message(total_pages: int, fetch_mode: str, auth_mode: str) -> str:
    """Explain why chapter delivery failed, distinguishing real causes."""
    if total_pages <= 0:
        return "该章节暂无可用页面。"
    if fetch_mode == "download":
        if auth_mode and auth_mode != "none":
            return (
                f"所有 {total_pages} 页图片下载失败。当前 Suwayomi 开启了 "
                f"{auth_mode} 认证，请检查认证用户名/密码是否正确。"
            )
        return (
            f"所有 {total_pages} 页图片下载失败，"
            "请检查 Suwayomi 服务是否正常运行，或尝试更换图片获取方式。"
        )
    if auth_mode and auth_mode != "none":
        return "图片 URL 模式不兼容带认证的 Suwayomi 服务器，请改用下载模式。"
    return "图片加载失败，请稍后重试。"


def find_chapters_by_num(chapters: list[Chapter], chapter_num_f: float) -> list[Chapter]:
    return [ch for ch in chapters if abs(ch.chapter_number - chapter_num_f) < _NUMBER_EPS]


def find_chapter_by_id(chapters: list[Chapter], chapter_id: int) -> Chapter | None:
    for ch in chapters:
        if ch.id == chapter_id:
            return ch
    return None


def _usage_line(cmd: str, manga_name_or_id: str, tail: str) -> str:
    manga = sanitize_for_message(manga_name_or_id, limit=80)
    return f"用法: /漫画 {cmd} {manga} {tail}"


def _chapter_choice_line(chapter: Chapter) -> str:
    name = sanitize_for_message(chapter.name, limit=80)
    head = f"#{fmt_chapter_num(chapter.chapter_number)} {name}".strip()
    scanlator = sanitize_for_message(chapter.scanlator, limit=20)
    if scanlator:
        head += f" · {scanlator}"
    return f"  {head} (ID:{chapter.id})"


def _choice_block(
    chapters: list[Chapter],
    cmd: str,
    manga_name_or_id: str,
    limit: int = 10,
    usage_tail: str | None = None,
) -> list[str]:
    lines = [_chapter_choice_line(ch) for ch in chapters[:limit]]
    if len(chapters) > limit:
        lines.append(f"  … 共 {len(chapters)} 个")
    lines.append(
        _usage_line(cmd, manga_name_or_id, usage_tail or f"ID:{chapters[0].id}")
    )
    return lines


def _suggest_chapter_selector(chapters: list[Chapter], chapter: Chapter) -> str | None:
    """Return a copy-pasteable selector for `chapter`, preferring its name.

    Uses the name only when feeding it back resolves to this exact chapter and
    it has no whitespace (the read command cannot carry multiword names yet).
    """
    name = (chapter.name or "").strip()
    if not name or any(ch.isspace() for ch in name):
        return None
    if sanitize_for_message(name, limit=80) != name:
        return None
    matches, kind = match_chapters(chapters, name)
    if kind == "matched" and matches and matches[0].id == chapter.id:
        return name
    return None


def _is_canonical_chapter_name(chapter: Chapter, num: float) -> bool:
    number_text = re.escape(str(fmt_chapter_num(num)))
    return re.fullmatch(
        rf"第?{number_text}[话話章]", chapter_name_key(chapter.name)
    ) is not None


def _first_chapter_suggestion(
    chapters: list[Chapter], matches: list[Chapter], num: float | None
) -> str | None:
    ordered = matches
    if num is not None:
        ordered = sorted(matches, key=lambda ch: not _is_canonical_chapter_name(ch, num))
    for chapter in ordered:
        suggestion = _suggest_chapter_selector(chapters, chapter)
        if suggestion:
            return suggestion
    return None


def _selector_text(chapter_num: str) -> str:
    return sanitize_for_message(chapter_num, limit=40) or "（空）"


def resolve_chapter(
    chapters: list[Chapter], chapter_num: str, manga_name_or_id: str, cmd: str
) -> tuple[Chapter | None, str | None]:
    norm = unicodedata.normalize("NFKC", str(chapter_num or "")).strip().casefold()
    norm = norm.replace("：", ":")
    if norm.startswith("id:"):
        try:
            cid = int(norm[3:])
        except ValueError:
            return None, "章节 ID 格式无效。示例: ID:123"
        target = find_chapter_by_id(chapters, cid)
        if target:
            return target, None
        return None, f"未找到 ID 为 {cid} 的章节。"

    input_text = _selector_text(chapter_num)
    matches, kind = match_chapters(chapters, chapter_num)
    if kind == "matched":
        return matches[0], None

    if kind == "not_found":
        return None, (
            f"未找到「{input_text}」对应的章节。"
            "可用：1、38.5、第5话、第1卷、章节名，或 ID:123；\n"
            f"也可先看章节列表：/漫画 章节 {sanitize_for_message(manga_name_or_id, limit=80)}"
        )

    number = parse_chapter_number_text(chapter_num)
    number_text = fmt_chapter_num(number) if number is not None else input_text

    if kind == "unit_mismatch":
        units = _units_after_number(chapter_name_key(chapter_num), number)
        unit_label = "卷" if "volume" in units else "话"
        return None, "\n".join(
            [f"「{input_text}」未匹配到{unit_label}，编号 {number_text} 只有："]
            + _choice_block(matches, cmd, manga_name_or_id)
        )

    if kind == "name_conflict":
        chapter = matches[0]
        name = sanitize_for_message(chapter.name, limit=80)
        return None, "\n".join(
            [
                f"编号 {number_text} 的章节名是「{name}」，与输入「{input_text}」不一致：",
                _chapter_choice_line(chapter).strip(),
                _usage_line(
                    cmd, manga_name_or_id, f"{number_text}  或  ID:{chapter.id}"
                ),
            ]
        )

    suggested = _first_chapter_suggestion(chapters, matches, number)
    if suggested:
        header = f"「{input_text}」匹配到 {len(matches)} 个章节，可用章节名或 ID 指定："
        tail = suggested
    else:
        header = f"「{input_text}」匹配到 {len(matches)} 个章节，请用 ID 指定："
        tail = f"ID:{matches[0].id}"
    return None, "\n".join(
        [header] + _choice_block(matches, cmd, manga_name_or_id, usage_tail=tail)
    )



def split_search_query(message_str: str, keyword: str) -> tuple[str, str]:
    """Split a search command message into (keyword, source_hint).

    AstrBot's command handler splits arguments by spaces, so a trailing source
    name like "/漫画 搜索 安达与岛村 再漫画" is lost from the keyword param.
    Parse the full message instead, falling back to the keyword param.
    """
    raw = (message_str or "").strip()
    tokens = raw.split()
    args = ""
    try:
        idx = tokens.index("搜索")
        args = " ".join(tokens[idx + 1:]).strip()
    except ValueError:
        pass
    if not args:
        args = (keyword or "").strip()

    words = args.rsplit(" ", 1)
    if len(words) == 2:
        return words[0].strip(), words[1].strip()
    return args, ""


def match_source_hint(sources: list[Source], hint: str) -> Source | None:
    """Match a user-provided source hint to a source.

    Matches when the hint is a prefix of the source's name or display name,
    or equals its language code. The local source (id "0") is excluded — it
    crashes searches. A hint that does not match any source is treated as part
    of the manga keyword by the caller. Normalization is shared with the
    strict config resolver, but the first hit wins (temporary user input).
    """
    hint_norm = _normalize_source_text(hint)
    if not hint_norm:
        return None
    for src in sources:
        if str(src.id) == "0":
            continue
        name = _normalize_source_text(src.name)
        display, display_compact = _source_display_forms(src.display_name)
        core = _source_display_core(display)
        lang = _normalize_source_text(src.lang)
        if (
            hint_norm in (name, display, display_compact, core, lang)
            or name.startswith(hint_norm)
            or display.startswith(hint_norm)
            or display_compact.startswith(hint_norm)
            or core.startswith(hint_norm)
        ):
            return src
    return None


_source_ref_warnings: set[tuple[str, str]] = set()


def reset_source_selection_warnings() -> None:
    """Forget one-time source-ref warnings (after a config save or in tests)."""
    _source_ref_warnings.clear()


def _normalize_source_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _source_display_core(display_name: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*$", "", display_name or "").strip()


def _source_display_forms(display_name: str) -> tuple[str, str]:
    """Return normalized display name and its no-space-before-paren variant."""
    display = _normalize_source_text(display_name)
    return display, re.sub(r"\s+\(", "(", display)


def _source_candidates(matches: list[Source]) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    for source in matches:
        name = source.display_name or source.name
        if name in seen:
            continue
        seen.add(name)
        # 源站/扩展提供的显示名是不可信文本：日志里不得带换行伪造条目。
        candidates.append(sanitize_for_message(name, limit=40))
        if len(candidates) >= 5:
            break
    return candidates


def _warn_source_ref(
    kind: str, ref: str, reason: str, candidates: list[str]
) -> None:
    key = (kind, ref)
    if key in _source_ref_warnings:
        return
    _source_ref_warnings.add(key)
    if reason == "ambiguous":
        detail = "匹配到多个源（" + "、".join(candidates) + "）"
    elif reason == "no_match":
        detail = "未匹配到任何源"
    else:
        detail = "引用为空或格式无效"
    safe_ref = sanitize_for_message(ref, limit=40)
    logger.warning(
        f"[{_PLUGIN_NAME}] {kind}源引用「{safe_ref}」{detail}，已跳过该项"
    )


def resolve_source_ref(
    sources: list[Source], ref: str
) -> tuple[Source | None, str, list[str]]:
    """Resolve a display-name or ``ID:<id>`` reference to one source.

    Returns ``(source, reason, candidates)`` where reason is one of
    ``ok``/``no_match``/``ambiguous``/``invalid``. Local (id "0") never
    resolves. Exact tiers run before prefix matching, and prefix candidates
    must be unique; command hints deliberately keep their own first-match
    semantics.
    """
    usable = [source for source in sources if str(source.id) != "0"]
    norm = _normalize_source_text(ref)
    if not norm:
        return None, "invalid", []

    id_match = re.fullmatch(r"id:\s*(\d+)", norm)
    if id_match:
        target = id_match.group(1)
        for source in usable:
            if str(source.id) == target:
                return source, "ok", []
        return None, "no_match", []

    exact = [
        source
        for source in usable
        if norm in _source_display_forms(source.display_name)
    ]
    if len(exact) == 1:
        return exact[0], "ok", []
    if len(exact) > 1:
        return None, "ambiguous", _source_candidates(exact)

    exact = [
        source for source in usable if _normalize_source_text(source.name) == norm
    ]
    if len(exact) == 1:
        return exact[0], "ok", []
    if len(exact) > 1:
        return None, "ambiguous", _source_candidates(exact)

    exact = [
        source
        for source in usable
        if _source_display_core(_source_display_forms(source.display_name)[0]) == norm
    ]
    if len(exact) == 1:
        return exact[0], "ok", []
    if len(exact) > 1:
        return None, "ambiguous", _source_candidates(exact)

    prefixed = [
        source
        for source in usable
        if any(
            _normalize_source_text(value).startswith(norm)
            for value in (
                source.name,
                *_source_display_forms(source.display_name),
                _source_display_core(_source_display_forms(source.display_name)[0]),
            )
        )
    ]
    if len(prefixed) == 1:
        return prefixed[0], "ok", []
    if len(prefixed) > 1:
        return None, "ambiguous", _source_candidates(prefixed)
    return None, "no_match", []


def filter_blocked_sources(
    sources: list[Source], blocklist: list[str] | tuple[str, ...]
) -> list[Source]:
    """Drop explicitly blocked sources; ambiguous refs never block anything."""
    blocked: set[str] = set()
    for raw_ref in blocklist or ():
        ref = str(raw_ref)
        source, reason, candidates = resolve_source_ref(sources, ref)
        if source is not None:
            blocked.add(str(source.id))
            continue
        _warn_source_ref("屏蔽", ref, reason, candidates)
    return [source for source in sources if str(source.id) not in blocked]


def visible_sources_for_config(sources: list[Source], config: dict) -> list[Source]:
    return filter_blocked_sources(
        sources,
        config_str_list(get_config_value(config, "search_source_blocklist", [])),
    )


def searchable_sources_for_config(sources: list[Source], config: dict) -> list[Source]:
    """Visible sources excluding Local; warn once when everything is blocked."""
    visible = visible_sources_for_config(sources, config)
    searchable = [source for source in visible if str(source.id) != "0"]
    blocklist = config_str_list(
        get_config_value(config, "search_source_blocklist", [])
    )
    if sources and blocklist and not searchable:
        key = ("屏蔽", "<全部>")
        if key not in _source_ref_warnings:
            _source_ref_warnings.add(key)
            logger.warning(
                f"[{_PLUGIN_NAME}] search_source_blocklist 屏蔽了全部可搜索源，"
                "搜索将没有可用源"
            )
    return searchable


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(parsed, maximum))


def _source_extension_key(source: Source) -> str:
    return source.name.strip().casefold() or source.display_name.strip().casefold()


def _lang_preference_rank(lang: str, langs: list[str]) -> int:
    value = (lang or "").strip().casefold()
    for index, pref in enumerate(langs):
        pref_norm = pref.strip().casefold()
        if value == pref_norm or value.startswith(pref_norm + "-"):
            return index
    return len(langs)


def select_search_sources(
    sources: list[Source],
    source_hint: str,
    default_source_id: Any,
    max_sources: int,
    *,
    priority: list[str] | tuple[str, ...] = (),
    langs: list[str] | tuple[str, ...] = (),
    blocklist: list[str] | tuple[str, ...] = (),
) -> list[Source]:
    usable = [source for source in sources if str(source.id) != "0"]
    usable = filter_blocked_sources(usable, blocklist)
    limit = _bounded_int(max_sources, 5, 1, 10)

    hint = source_hint.strip().casefold()
    if hint:
        matches = [
            source
            for source in usable
            if hint in source.name.casefold()
            or hint in source.display_name.casefold()
            or hint == source.lang.casefold()
        ]
        return matches[:limit]

    default_sid = str(default_source_id or "0")
    if default_sid != "0":
        matches = [source for source in usable if str(source.id) == default_sid]
        if matches:
            return matches
        if any(str(source.id) == default_sid for source in sources):
            logger.debug(
                f"[{_PLUGIN_NAME}] 默认搜索源 ID {default_sid} 已被屏蔽，忽略锁定"
            )

    lang_prefs = [str(pref) for pref in (langs or ())]
    selected: list[Source] = []
    selected_ids: set[str] = set()
    for raw_ref in priority or ():
        ref = str(raw_ref)
        source, reason, candidates = resolve_source_ref(usable, ref)
        if source is None:
            _warn_source_ref("置顶", ref, reason, candidates)
            continue
        source_id = str(source.id)
        if source_id in selected_ids:
            continue
        selected_ids.add(source_id)
        selected.append(source)

    represented = {_source_extension_key(source) for source in selected}
    rest = [source for source in usable if str(source.id) not in selected_ids]
    diversity: dict[str, int] = {}
    seen_extensions = set(represented)
    for source in rest:
        key = _source_extension_key(source)
        diversity[str(source.id)] = 0 if key not in seen_extensions else 1
        seen_extensions.add(key)

    ordered = sorted(
        enumerate(rest),
        key=lambda item: (
            _lang_preference_rank(item[1].lang, lang_prefs),
            diversity[str(item[1].id)],
            item[0],
        ),
    )
    picked: list[Source] = []
    skipped_variants: list[Source] = []
    for _, source in ordered:
        if len(selected) + len(picked) >= limit:
            break
        key = _source_extension_key(source)
        if key in represented:
            skipped_variants.append(source)
            continue
        represented.add(key)
        picked.append(source)
    # 名额未满时用同扩展的变体补足，保持旧版 primary+variants 的默认顺序。
    for source in skipped_variants:
        if len(selected) + len(picked) >= limit:
            break
        picked.append(source)

    result = (selected + picked)[:limit]
    logger.debug(
        f"[{_PLUGIN_NAME}] 搜索选源: {[source.display_name for source in result]} "
        f"(上限 {limit}, 语言偏好 {lang_prefs})"
    )
    return result


def select_search_sources_for_config(
    sources: list[Source],
    config: dict,
    *,
    source_hint: str = "",
    max_sources: int | None = None,
) -> list[Source]:
    if max_sources is None:
        max_sources = _bounded_int(
            get_config_value(config, "search_max_sources", 5), 5, 1, 10
        )
    return select_search_sources(
        sources,
        source_hint,
        get_config_value(config, "default_source_id", 0),
        max_sources,
        priority=config_str_list(
            get_config_value(config, "search_source_priority", [])
        ),
        langs=config_str_list(get_config_value(config, "search_source_langs", [])),
        blocklist=config_str_list(
            get_config_value(config, "search_source_blocklist", [])
        ),
    )


def ttl_cache_store(
    cache: dict[str, tuple[float, Any]],
    key: str,
    value: Any,
    max_entries: int,
    now: float | None = None,
) -> None:
    """Store an entry; evict the oldest entry when over the cap.

    TTL is enforced on lookup via `ttl_cache_lookup`, not at write time.
    """
    cache[key] = (now if now is not None else time.time(), value)
    if len(cache) > max_entries:
        oldest = min(cache, key=lambda k: cache[k][0])
        del cache[oldest]


def ttl_cache_lookup(
    cache: dict[str, tuple[float, Any]],
    key: str,
    ttl: float,
    now: float | None = None,
) -> Any:
    """Return a non-expired entry or None (expired entries are removed)."""
    entry = cache.get(key)
    if entry is None:
        return None
    ts, value = entry
    if (now if now is not None else time.time()) - ts > ttl:
        cache.pop(key, None)
        return None
    return value


async def get_chapter_timestamp(
    get_kv_data: Callable, manga_id: int
) -> float:
    async with _ts_lock:
        data = await get_kv_data(KV_CHAPTER_TS, {})
        return data.get(str(manga_id), 0)


async def set_chapter_timestamp(
    get_kv_data: Callable,
    put_kv_data: Callable,
    manga_id: int,
):
    async with _ts_lock:
        data = await get_kv_data(KV_CHAPTER_TS, {})
        data[str(manga_id)] = time.time()
        await put_kv_data(KV_CHAPTER_TS, data)


async def get_or_fetch_chapters(
    client: SuwayomiClient,
    get_kv_data: Callable,
    put_kv_data: Callable,
    config: dict,
    manga_id: int,
    force: bool = False,
) -> list[Chapter] | None:
    cache_hours = get_config_value(config, "chapter_cache_hours", 6)
    if cache_hours < -1:
        cache_hours = 0

    logger.debug(
        f"[{_PLUGIN_NAME}] get_or_fetch_chapters(manga_id={manga_id}, "
        f"force={force}, cache_hours={cache_hours})"
    )

    if cache_hours == -1:
        try:
            chapters = await client.fetch_chapters(manga_id)
            if chapters:
                await set_chapter_timestamp(get_kv_data, put_kv_data, manga_id)
            logger.debug(
                f"[{_PLUGIN_NAME}] 从源拉取章节(always): manga_id={manga_id}, "
                f"{len(chapters) if chapters else 0} 章节"
            )
            return chapters
        except SuwayomiError:
            logger.debug(
                f"[{_PLUGIN_NAME}] 源拉取失败，回退DB: manga_id={manga_id}"
            )
            return await client.get_chapters(manga_id)

    should_fetch = force

    if not should_fetch and cache_hours > 0:
        last_ts = await get_chapter_timestamp(get_kv_data, manga_id)
        if last_ts == 0 or (time.time() - last_ts) > cache_hours * 3600:
            should_fetch = True
            logger.debug(
                f"[{_PLUGIN_NAME}] 缓存过期或无记录: manga_id={manga_id}, "
                f"last_ts={last_ts}"
            )

    if not should_fetch:
        chapters = await client.get_chapters(manga_id)
        if chapters:
            logger.debug(
                f"[{_PLUGIN_NAME}] 缓存命中: manga_id={manga_id}, "
                f"{len(chapters)} 章节"
            )
            return chapters
        should_fetch = True
        logger.debug(
            f"[{_PLUGIN_NAME}] DB为空，触发源拉取: manga_id={manga_id}"
        )

    chapters = await client.fetch_chapters(manga_id)
    if chapters:
        await set_chapter_timestamp(get_kv_data, put_kv_data, manga_id)
    logger.debug(
        f"[{_PLUGIN_NAME}] 从源拉取章节: manga_id={manga_id}, "
        f"{len(chapters) if chapters else 0} 章节"
    )
    return chapters


_ID_REF_RE = re.compile(r"id\s*[:：]\s*(\d+)", re.IGNORECASE)
_BARE_INDEX_RE = re.compile(r"\d+")


def parse_manga_ref(text: str) -> tuple[str, int | str]:
    """Classify a manga reference as ("id", n) | ("index", n) | ("name", text).

    ``ID:151`` (any case, full-width colon/digits, spaces around the number)
    is an explicit manga id. A bare integer is a search-result index. Anything
    else stays a name, returned as the caller's original text.
    """
    norm = unicodedata.normalize("NFKC", str(text)).strip()
    id_match = _ID_REF_RE.fullmatch(norm)
    if id_match:
        return "id", int(id_match.group(1))
    if _BARE_INDEX_RE.fullmatch(norm):
        return "index", int(norm)
    return "name", str(text).strip()


async def _resolve_by_search_index(
    client: SuwayomiClient,
    index_lookup: Callable[[str, str], tuple[Manga | None, int]] | None,
    umo: str,
    number: int,
    cmd: str,
) -> tuple[Manga | None, str | None]:
    """Resolve a search-result index, explaining the miss in actionable terms."""
    manga: Manga | None = None
    count = 0
    if index_lookup is not None:
        try:
            manga, count = index_lookup(umo, str(number))
        except Exception as exc:
            logger.debug(f"[{_PLUGIN_NAME}] 搜索编号查询失败 {number}: {exc}")
            manga, count = None, 0
    if manga is not None:
        logger.debug(
            f"[{_PLUGIN_NAME}] 按搜索编号命中: #{number} -> manga_id={manga.id} "
            f"(缓存 {count} 条)"
        )
        return manga, None

    id_exists = False
    try:
        await client.get_manga(number)
        id_exists = True
    except MangaNotFoundError:
        pass
    except Exception as exc:
        # The probe is best-effort, but a transport/GraphQL failure means we
        # cannot tell "no such manga" from "server is down"; say so instead of
        # telling the user to search again.
        logger.warning(f"[{_PLUGIN_NAME}] 编号 {number} 的 ID 探测失败: {exc}")
        return None, "漫画服务暂时不可用，请稍后重试。"
    logger.debug(
        f"[{_PLUGIN_NAME}] 搜索编号未命中: #{number} (缓存 {count} 条, "
        f"ID存在={id_exists})"
    )

    suffix = "" if cmd == "章节" else " <章节>"
    if not count:
        if id_exists:
            return None, (
                "当前没有可用的搜索结果编号（搜索结果 10 分钟内有效）。\n"
                f"若你指的是漫画 ID，请用: /漫画 {cmd} ID:{number}{suffix}"
            )
        return None, (
            "当前没有可用的搜索结果编号（搜索结果 10 分钟内有效）。\n"
            "请先「漫画 搜索 <关键词>」，或用「ID:数字」/ 名称指定漫画。"
        )
    if id_exists:
        return None, (
            f"{number} 是漫画 ID，但不在本次搜索结果里。\n"
            f"改用: /漫画 {cmd} ID:{number}{suffix}"
        )
    return None, (
        f"本次搜索结果只有 1–{count} 号，没有 {number} 号。\n"
        "请重新「漫画 搜索」，或用名称指定漫画。"
    )


async def resolve_manga(
    client: SuwayomiClient,
    sub_mgr: SubscriptionManager,
    umo: str,
    name_or_id: str,
    cmd: str,
    *,
    index_lookup: Callable[[str, str], tuple[Manga | None, int]] | None = None,
) -> tuple[Manga | None, str | None]:
    kind, value = parse_manga_ref(name_or_id)
    if kind == "id":
        try:
            return await client.get_manga(int(value)), None
        except MangaNotFoundError:
            return None, f"未找到 ID:{value} 的漫画。"
    if kind == "index":
        return await _resolve_by_search_index(
            client, index_lookup, umo, int(value), cmd
        )

    manga_name = str(value)
    norm_input = normalize_zh(manga_name)
    subs = await sub_mgr.get_subscriptions(umo)
    for s in subs:
        if norm_input in normalize_zh(s["title"]):
            try:
                manga = await client.get_manga(s["manga_id"])
                return manga, None
            except SuwayomiError:
                continue

    try:
        mangas = await client.search_manga_by_title(manga_name)
        if len(mangas) == 0:
            return None, "未找到该漫画。"
        if len(mangas) == 1:
            return mangas[0], None

        src_map: dict[str, str] = {}
        try:
            sources = await client.get_sources()
            src_map = {
                str(s.id): sanitize_for_message(s.display_name, limit=40)
                for s in sources
            }
        except Exception as exc:
            logger.debug(f"[{_PLUGIN_NAME}] 多结果引导获取源名失败: {exc}")

        lines = [f"找到多个结果，请使用 ID 指定。例如: /漫画 {cmd} ID:{mangas[0].id}"]
        for m in mangas:
            status = STATUS_EMOJI.get(m.status, "未知")
            src_name = src_map.get(str(m.source_id), f"源{m.source_id}")
            lines.append(
                f"  ID:{m.id}: {sanitize_for_message(m.title, limit=80)} [{status}] ({src_name})"
            )
        return None, "\n".join(lines)
    except Exception as e:
        logger.error(f"[{_PLUGIN_NAME}] resolve_manga error: {e}")
        return None, "查找漫画失败。"


async def refresh_truncated_titles(
    client: SuwayomiClient,
    mangas: list[Manga],
    limit: int = 5,
    timeout: float = 10.0,
) -> int:
    """并发刷新疑似被源站截断的标题（原地替换 manga.title），返回刷新成功数。

    只处理以 .. / 。。 / … 结尾的标题；刷新失败或结果仍疑似截断则保留原标题，
    后续排序走反向包含兜底。
    """
    targets = [m for m in mangas if looks_truncated(m.title)][: max(0, limit)]
    if not targets:
        return 0

    async def _refresh(manga: Manga) -> bool:
        try:
            fresh = await asyncio.wait_for(
                client.fetch_manga_details(manga.id), timeout
            )
        except Exception as exc:
            logger.debug(
                f"[{_PLUGIN_NAME}] 截断标题刷新失败(manga={manga.id}): {exc}"
            )
            return False
        if fresh and fresh.title and not looks_truncated(fresh.title):
            manga.title = fresh.title
            return True
        return False

    results = await asyncio.gather(*(_refresh(m) for m in targets))
    refreshed = sum(1 for ok in results if ok)
    logger.debug(
        f"[{_PLUGIN_NAME}] 截断标题刷新: 尝试 {len(targets)} 条, 成功 {refreshed} 条"
    )
    return refreshed


async def search_best_match(
    client: SuwayomiClient,
    config: dict,
    name: str,
    source_filter: Source | None = None,
) -> tuple[Manga | None, str | None]:
    all_sources = await client.get_sources()
    if not all_sources:
        return None, "未找到已安装的漫画源"
    sources = searchable_sources_for_config(all_sources, config)
    if not sources:
        return None, "当前没有可用的漫画源"

    visible_ids = {str(source.id) for source in sources}
    if source_filter:
        if str(source_filter.id) not in visible_ids:
            return None, "未找到指定漫画源"
        target_sources = [source_filter]
    else:
        # Same selection as the AI tool path; the cap stays at 3 for batch
        # subscribe speed, independent of search_max_sources. Resolve the
        # blocklist once against the full catalog.
        target_sources = select_search_sources_for_config(
            all_sources, config, max_sources=3
        )

    for src in target_sources:
        try:
            result = await client.search_manga(src.id, name)
        except Exception as e:
            logger.warning(
                f"[{_PLUGIN_NAME}] 批量订阅搜索源 {src.name} 失败: {e}"
            )
            continue
        if result.mangas:
            # 源内按标题相关度选优，不再盲取第一条
            ranked, _ = rank_items(name, result.mangas, title_of=lambda m: m.title)
            # 配置可能在搜索 await 期间被保存：返回前按当前屏蔽列表复验。
            current_ids = {
                str(source.id)
                for source in searchable_sources_for_config(all_sources, config)
            }
            if str(ranked[0].source_id) not in current_ids:
                continue
            return ranked[0], None

    return None, "未找到匹配结果"
