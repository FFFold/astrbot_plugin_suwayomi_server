"""Tests for the structured, side-effect-free AI tool service layer."""

import asyncio

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import suwayomi.ai_service as ai_service

from suwayomi.ai_service import (
    AiInteractionState,
    chapter_to_agent_dict,
    get_chapters_for_agent,
    get_subscriptions_for_agent,
    is_successful_conversation_reset,
    manga_to_agent_dict,
    search_manga_for_agent,
    select_search_sources,
    subscribe_manga_for_agent,
    unsubscribe_manga_for_agent,
)
from suwayomi.models import Chapter, Manga, SearchResult, Source


def test_manga_to_agent_dict_strips_extension_metadata():
    manga = Manga(
        id=1,
        source_id=1,
        url="",
        title="一拳超人",
        description=(
            "👁 120 · 🔖 7\n\n"
            "兴趣使然成为英雄的琦玉\n\n"
            "**Alternative Names:**\n- One Punch Man"
        ),
    )
    assert manga_to_agent_dict(manga)["description"] == "兴趣使然成为英雄的琦玉"
    assert manga.description.startswith("👁")


def test_chapter_to_agent_dict_includes_scanlator():
    chapter = Chapter(id=1, url="", name="第1话", chapter_number=1,
                      scanlator="其它汉化版")
    assert chapter_to_agent_dict(chapter)["scanlator"] == "其它汉化版"


def test_chapter_to_agent_dict_omits_suwayomi_download_flag():
    chapter = Chapter(id=1, url="", name="第1话", chapter_number=1,
                      is_downloaded=True)
    assert "is_downloaded" not in chapter_to_agent_dict(chapter)


def test_chapter_to_agent_dict_sanitizes_scanlator():
    chapter = Chapter(id=1, url="", name="第1话", chapter_number=1,
                      scanlator="连\n载\x1b" + "甲" * 30)
    value = chapter_to_agent_dict(chapter)["scanlator"]
    assert "\n" not in value and "\x1b" not in value
    assert len(value) <= 20


def _source(source_id: str, name: str, lang: str = "zh") -> Source:
    return Source(id=source_id, name=name, lang=lang, display_name=name)


def _manga(manga_id: int, title: str, source_id: int = 1) -> Manga:
    return Manga(
        id=manga_id,
        source_id=source_id,
        url="",
        title=title,
        author="ONE",
        description="兴趣使然成为英雄的琦玉",
        genre=["动作", "喜剧"],
    )


def _chapter(chapter_id: int, number: float, source_order: int) -> Chapter:
    return Chapter(
        id=chapter_id,
        url="",
        name=f"第{number:g}话",
        chapter_number=number,
        source_order=source_order,
        manga_id=10,
    )


def test_select_search_sources_skips_local_and_matches_hint():
    sources = [_source("0", "Local"), _source("1", "拷贝漫画"), _source("2", "MangaDex", "en")]
    selected = select_search_sources(sources, "拷贝", 0, 5)
    assert [source.id for source in selected] == ["1"]


def test_select_search_sources_honors_default_source():
    sources = [_source("1", "A"), _source("2", "B")]
    selected = select_search_sources(sources, "", 2, 5)
    assert [source.id for source in selected] == ["2"]


def test_select_search_sources_prefers_different_extensions_before_variants():
    sources = [
        Source(id="1", name="MangaDex", lang="en", display_name="MangaDex (EN)"),
        Source(id="2", name="MangaDex", lang="ja", display_name="MangaDex (JA)"),
        Source(id="3", name="CopyManga", lang="zh", display_name="拷贝漫画"),
        Source(id="4", name="Baozi", lang="zh", display_name="包子漫画"),
    ]

    selected = select_search_sources(sources, "", 0, 3)

    assert [source.id for source in selected] == ["1", "3", "4"]


def test_ai_interaction_state_isolates_group_senders_and_expires():
    state = AiInteractionState(ttl=600)
    sender_a = ("qq:group:123", "user-a")
    sender_b = ("qq:group:123", "user-b")
    state.remember_chapters(sender_a, 10, {100}, now=1000)

    assert state.was_chapter_exposed(sender_a, 10, 100, now=1001) is True
    assert state.was_chapter_exposed(sender_b, 10, 100, now=1001) is False
    assert state.was_chapter_exposed(sender_a, 10, 100, now=1601) is False


def test_ai_interaction_state_clear_origin_is_scoped():
    state = AiInteractionState(ttl=600)
    sender_a = ("qq:group:123", "user-a")
    sender_b = ("qq:group:123", "user-b")
    other_group = ("qq:group:456", "user-a")
    for scope in (sender_a, sender_b, other_group):
        state.remember_chapters(scope, 10, {100}, now=1000)

    state.clear_origin("qq:group:123")

    assert state.was_chapter_exposed(sender_a, 10, 100, now=1001) is False
    assert state.was_chapter_exposed(sender_b, 10, 100, now=1001) is False
    assert state.was_chapter_exposed(other_group, 10, 100, now=1001) is True


def test_ai_interaction_state_evicts_oldest_beyond_max():
    state = AiInteractionState(ttl=600, max_entries=2)
    state.remember_chapters(("o", "u1"), 1, {10}, now=100.0)
    state.remember_chapters(("o", "u2"), 2, {20}, now=200.0)
    state.remember_chapters(("o", "u3"), 3, {30}, now=300.0)
    assert state.was_chapter_exposed(("o", "u1"), 1, 10, now=301.0) is False
    assert state.was_chapter_exposed(("o", "u2"), 2, 20, now=301.0) is True
    assert state.was_chapter_exposed(("o", "u3"), 3, 30, now=301.0) is True


def _chapter_with_name(chapter_id: int, name: str, number: float) -> Chapter:
    return Chapter(
        id=chapter_id,
        url="",
        name=name,
        chapter_number=number,
        source_order=chapter_id,
        manga_id=10,
    )


def test_select_chapter_candidates_missing_number_returns_friendly_error():
    from suwayomi.ai_service import _select_chapter_candidates

    chapters = [_chapter(100, 1.0, 1)]
    selected, candidates, err = _select_chapter_candidates(chapters, "第5话")
    assert selected is None
    assert candidates == []
    assert err is not None and "未找到" in err


def test_selector_rejects_chapter_names_and_volumes():
    from suwayomi.ai_service import _select_chapter_candidates

    chapters = [_chapter_with_name(2531, "第01话", 1)]
    for selector in ("番外篇1", "第1卷", "单行本：第01卷"):
        selected, candidates, err = _select_chapter_candidates(chapters, selector)
        assert selected is None and candidates == [] and err


def test_selector_accepts_number_forms():
    from suwayomi.ai_service import _select_chapter_candidates

    chapters = [
        _chapter_with_name(2531, "第01话", 1),
        _chapter_with_name(2539, "单行本：第02卷", 2),
    ]
    for selector in ("1", "第01话", "#1"):
        selected, _, err = _select_chapter_candidates(chapters, selector)
        assert err is None and selected.id == 2531


def test_selector_accepts_negative_and_leading_dot_numbers():
    from suwayomi.ai_service import _select_chapter_candidates

    chapters = [
        _chapter_with_name(300, "第-1话", -1),
        _chapter_with_name(301, "第0.5话", 0.5),
    ]
    selected, _, err = _select_chapter_candidates(chapters, "-1")
    assert err is None and selected.id == 300
    selected, _, err = _select_chapter_candidates(chapters, ".5")
    assert err is None and selected.id == 301


def test_selector_accepts_fullwidth_id():
    from suwayomi.ai_service import _select_chapter_candidates

    chapters = [_chapter_with_name(2531, "第01话", 1)]
    selected, _, err = _select_chapter_candidates(chapters, "ＩＤ：2531")
    assert err is None and selected.id == 2531


def test_successful_conversation_reset_detection():
    marked_event = SimpleNamespace(
        get_extra=lambda key, default=False: key == "_clean_group_context_session",
        get_result=lambda: None,
    )
    third_party_event = SimpleNamespace(
        get_extra=lambda _key, default=False: default,
        get_result=lambda: SimpleNamespace(
            chain=[SimpleNamespace(text="✅ Conversation reset successfully.")]
        ),
    )
    failed_event = SimpleNamespace(
        get_extra=lambda _key, default=False: default,
        get_result=lambda: SimpleNamespace(
            chain=[SimpleNamespace(text="Reset command requires admin permission")]
        ),
    )

    assert is_successful_conversation_reset(marked_event) is True
    assert is_successful_conversation_reset(third_party_event) is True
    assert is_successful_conversation_reset(failed_event) is False


@pytest.mark.asyncio
async def test_agent_search_returns_stable_ids_and_survives_one_source_error():
    client = SimpleNamespace()
    client.get_sources = AsyncMock(return_value=[_source("1", "A"), _source("2", "B")])

    async def search(source_id, query):
        if str(source_id) == "1":
            return SearchResult(mangas=[_manga(10, "一拳超人")])
        raise RuntimeError("source unavailable")

    client.search_manga = search
    result = await search_manga_for_agent(
        client,
        {"ai_max_sources": 5, "ai_results_per_source": 5},
        "一拳超人",
    )

    assert result["success"] is True
    assert result["results"][0]["manga_id"] == 10
    assert result["results"][0]["description"]
    assert len(result["source_errors"]) == 1
    assert result["available_source_count"] == 2
    assert {source["source_id"] for source in result["available_sources"]} == {"1", "2"}


@pytest.mark.asyncio
async def test_agent_search_keeps_fast_results_when_one_source_times_out(monkeypatch):
    monkeypatch.setattr(ai_service, "_SOURCE_SEARCH_TIMEOUT_SEC", 0.01)
    client = SimpleNamespace()
    client.get_sources = AsyncMock(return_value=[_source("1", "Slow"), _source("2", "Fast")])

    async def search(source_id, query):
        if str(source_id) == "1":
            await asyncio.Event().wait()
        return SearchResult(mangas=[_manga(20, "碧蓝之海", int(source_id))])

    client.search_manga = search
    result = await search_manga_for_agent(
        client,
        {"ai_max_sources": 5, "ai_results_per_source": 5},
        "碧蓝之海",
    )

    assert result["success"] is True
    assert [manga["manga_id"] for manga in result["results"]] == [20]
    assert result["source_errors"] == [{"source": "Slow", "error": "搜索超时（0.01 秒）"}]


@pytest.mark.asyncio
async def test_agent_search_returns_complete_source_list_when_hint_misses():
    sources = [_source(str(index), f"Source {index}") for index in range(1, 26)]
    client = SimpleNamespace(get_sources=AsyncMock(return_value=sources))

    result = await search_manga_for_agent(client, {}, "测试", "不存在的源")

    assert result["success"] is False
    assert result["available_source_count"] == 25
    assert len(result["available_sources"]) == 25


@pytest.mark.asyncio
async def test_agent_search_all_sources_bypasses_limit_in_one_service_call():
    sources = [_source(str(index), f"Source {index}") for index in range(1, 13)]
    calls: list[str] = []
    client = SimpleNamespace(get_sources=AsyncMock(return_value=sources))

    async def search(source_id, query):
        calls.append(str(source_id))
        return SearchResult(
            mangas=[_manga(int(source_id), f"结果 {source_id}", int(source_id))]
        )

    client.search_manga = search
    result = await search_manga_for_agent(
        client,
        {"ai_max_sources": 2, "default_source_id": "1"},
        "测试漫画",
        source_hint="Source 1",
        search_all_sources=True,
    )

    assert result["success"] is True
    assert result["search_mode"] == "all"
    assert result["searched_source_count"] == 12
    assert calls == [str(index) for index in range(1, 13)]
    assert len(result["results"]) == 12
    assert "不要再按来源重复调用" in result["instruction"]


@pytest.mark.asyncio
async def test_agent_chapters_selects_latest_by_source_order():
    manga = _manga(10, "一拳超人")
    chapters = [_chapter(100, 1, 2), _chapter(200, 2, 1)]
    client = SimpleNamespace(
        get_manga=AsyncMock(return_value=manga),
        get_chapters=AsyncMock(return_value=chapters),
    )
    get_kv = AsyncMock(return_value={})
    put_kv = AsyncMock()

    result = await get_chapters_for_agent(
        client, get_kv, put_kv, {"chapter_cache_hours": 0}, 10, "latest"
    )

    assert result["success"] is True
    assert result["selected_chapter"]["chapter_id"] == 100
    assert result["manga"]["manga_id"] == 10


@pytest.mark.asyncio
async def test_agent_chapters_returns_ids_for_duplicate_numbers():
    manga = _manga(10, "测试漫画")
    chapters = [_chapter(100, 7, 1), _chapter(200, 7, 2)]
    client = SimpleNamespace(
        get_manga=AsyncMock(return_value=manga),
        get_chapters=AsyncMock(return_value=chapters),
    )

    result = await get_chapters_for_agent(
        client,
        AsyncMock(return_value={}),
        AsyncMock(),
        {"chapter_cache_hours": 0},
        10,
        "7",
    )

    assert result["success"] is False
    assert result["selected_chapter"] is None
    assert {chapter["chapter_id"] for chapter in result["chapters"]} == {100, 200}
    assert "明确选择" in result["error"]


@pytest.mark.asyncio
async def test_agent_chapters_supports_explicit_chapter_id():
    manga = _manga(10, "测试漫画")
    chapters = [_chapter(100, 7, 1), _chapter(200, 7, 2)]
    client = SimpleNamespace(
        get_manga=AsyncMock(return_value=manga),
        get_chapters=AsyncMock(return_value=chapters),
    )

    result = await get_chapters_for_agent(
        client,
        AsyncMock(return_value={}),
        AsyncMock(),
        {"chapter_cache_hours": 0},
        10,
        "ID:200",
    )

    assert result["success"] is True
    assert result["selected_chapter"]["chapter_id"] == 200


# ── subscribe_manga_for_agent ──────────────────────────────


@pytest.mark.asyncio
async def test_subscribe_manga_validates_manga_id():
    sub_mgr = SimpleNamespace()
    client = SimpleNamespace()
    result = await subscribe_manga_for_agent(
        client, sub_mgr, AsyncMock(), AsyncMock(), {}, "test:123", "not_int"
    )
    assert result["success"] is False
    assert "整数" in result["error"]


@pytest.mark.asyncio
async def test_subscribe_manga_handles_manga_not_found():
    client = SimpleNamespace(
        get_manga=AsyncMock(side_effect=RuntimeError("manga not found"))
    )
    sub_mgr = SimpleNamespace()
    result = await subscribe_manga_for_agent(
        client, sub_mgr, AsyncMock(), AsyncMock(), {}, "test:123", 999
    )
    assert result["success"] is False
    assert "获取漫画信息失败" in result["error"]


@pytest.mark.asyncio
async def test_subscribe_manga_already_subscribed():
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[
            {"manga_id": 10, "title": "一拳超人", "source_id": 1, "push_enabled": False}
        ])
    )
    result = await subscribe_manga_for_agent(
        client, sub_mgr, AsyncMock(), AsyncMock(), {}, "test:123", 10
    )
    assert result["success"] is True
    assert result["already_subscribed"] is True
    assert result["push_enabled"] is False  # not specified → inherit existing
    assert "已经订阅了" in result["message"]


@pytest.mark.asyncio
async def test_subscribe_manga_already_subscribed_enables_push():
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[
            {"manga_id": 10, "title": "一拳超人", "source_id": 1, "push_enabled": False}
        ]),
        subscribe=AsyncMock(),
        set_auto_push=AsyncMock(),
    )
    result = await subscribe_manga_for_agent(
        client, sub_mgr, AsyncMock(), AsyncMock(), {}, "test:123", 10, push_enabled=True
    )
    assert result["push_enabled"] is True
    sub_mgr.set_auto_push.assert_awaited_once_with(10, "test:123", True)
    assert "已开启自动推送" in result["message"]


@pytest.mark.asyncio
async def test_subscribe_manga_already_subscribed_disables_push():
    """LLM can downgrade push_enabled for an already-subscribed manga."""
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[
            {"manga_id": 10, "title": "一拳超人", "source_id": 1, "push_enabled": True}
        ]),
        set_auto_push=AsyncMock(),
    )
    result = await subscribe_manga_for_agent(
        client, sub_mgr, AsyncMock(), AsyncMock(), {}, "test:123", 10, push_enabled=False
    )
    assert result["success"] is True
    assert result["push_enabled"] is False
    sub_mgr.set_auto_push.assert_awaited_once_with(10, "test:123", False)
    assert "已关闭自动推送" in result["message"]


@pytest.mark.asyncio
async def test_subscribe_manga_already_subscribed_no_change():
    """Passing None should not alter existing push_enabled."""
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[
            {"manga_id": 10, "title": "一拳超人", "source_id": 1, "push_enabled": True}
        ]),
        set_auto_push=AsyncMock(),
    )
    result = await subscribe_manga_for_agent(
        client, sub_mgr, AsyncMock(), AsyncMock(), {}, "test:123", 10, push_enabled=None
    )
    assert result["success"] is True
    assert result["push_enabled"] is True
    sub_mgr.set_auto_push.assert_not_awaited()
    assert "已经订阅了" in result["message"]


@pytest.mark.asyncio
async def test_subscribe_manga_new_subscription():
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[]),
        subscribe=AsyncMock(),
        get_auto_push=AsyncMock(return_value=False),
        update_latest_chapter=AsyncMock(),
    )
    get_kv = AsyncMock(return_value={})
    put_kv = AsyncMock()
    result = await subscribe_manga_for_agent(
        client, sub_mgr, get_kv, put_kv, {}, "test:123", 10
    )
    assert result["success"] is True
    assert result["already_subscribed"] is False
    assert result["push_enabled"] is False
    sub_mgr.subscribe.assert_awaited_once_with(10, "一拳超人", 1, "test:123")
    sub_mgr.get_auto_push.assert_awaited_once_with(10, "test:123")


@pytest.mark.asyncio
async def test_subscribe_manga_new_subscription_with_push():
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[]),
        subscribe=AsyncMock(),
        set_auto_push=AsyncMock(),
        get_auto_push=AsyncMock(return_value=True),
        update_latest_chapter=AsyncMock(),
    )
    get_kv = AsyncMock(return_value={})
    put_kv = AsyncMock()
    result = await subscribe_manga_for_agent(
        client, sub_mgr, get_kv, put_kv, {}, "test:123", 10, push_enabled=True
    )
    assert result["success"] is True
    assert result["push_enabled"] is True
    sub_mgr.subscribe.assert_awaited_once()
    sub_mgr.set_auto_push.assert_awaited_once_with(10, "test:123", True)
    assert "开启自动推送" in result["message"]


@pytest.mark.asyncio
async def test_subscribe_manga_new_explicitly_disables_push():
    """When LLM explicitly sets push_enabled=False, override any preference."""
    manga = _manga(10, "一拳超人")
    client = SimpleNamespace(get_manga=AsyncMock(return_value=manga))
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[]),
        subscribe=AsyncMock(),
        set_auto_push=AsyncMock(),
        get_auto_push=AsyncMock(return_value=False),
        update_latest_chapter=AsyncMock(),
    )
    get_kv = AsyncMock(return_value={})
    put_kv = AsyncMock()
    result = await subscribe_manga_for_agent(
        client, sub_mgr, get_kv, put_kv, {}, "test:123", 10, push_enabled=False
    )
    assert result["success"] is True
    assert result["push_enabled"] is False
    sub_mgr.set_auto_push.assert_awaited_once_with(10, "test:123", False)


# ── get_subscriptions_for_agent ────────────────────────────


@pytest.mark.asyncio
async def test_get_subscriptions_for_agent_empty():
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[])
    )
    result = await get_subscriptions_for_agent(sub_mgr, "test:123")
    assert result["success"] is True
    assert result["subscription_count"] == 0
    assert result["subscriptions"] == []


@pytest.mark.asyncio
async def test_get_subscriptions_for_agent_with_data():
    subs_data = [
        {"manga_id": 10, "title": "一拳超人", "source_id": 1, "push_enabled": True},
        {"manga_id": 20, "title": "碧蓝之海", "source_id": 2, "push_enabled": False},
    ]
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=subs_data)
    )
    result = await get_subscriptions_for_agent(sub_mgr, "test:123")
    assert result["success"] is True
    assert result["subscription_count"] == 2
    assert result["subscriptions"] == subs_data


# ── unsubscribe_manga_for_agent ────────────────────────────


@pytest.mark.asyncio
async def test_unsubscribe_manga_validates_manga_id():
    sub_mgr = SimpleNamespace()
    result = await unsubscribe_manga_for_agent(sub_mgr, "test:123", "invalid")
    assert result["success"] is False
    assert "整数" in result["error"]


@pytest.mark.asyncio
async def test_unsubscribe_manga_not_subscribed():
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[])
    )
    result = await unsubscribe_manga_for_agent(sub_mgr, "test:123", 99)
    assert result["success"] is True
    assert result["was_subscribed"] is False
    assert result["manga_id"] == 99


@pytest.mark.asyncio
async def test_unsubscribe_manga_success():
    sub_mgr = SimpleNamespace(
        get_subscriptions=AsyncMock(return_value=[
            {"manga_id": 10, "title": "一拳超人", "source_id": 1, "push_enabled": True}
        ]),
        unsubscribe=AsyncMock(),
    )
    result = await unsubscribe_manga_for_agent(sub_mgr, "test:123", 10)
    assert result["success"] is True
    assert result["was_subscribed"] is True
    assert result["manga_id"] == 10
    assert result["title"] == "一拳超人"
    sub_mgr.unsubscribe.assert_awaited_once_with(10, "test:123")


@pytest.mark.asyncio
async def test_agent_search_results_sorted_by_relevance():
    """跨源结果按标题相关度降序（与 /漫画 搜索 共用打分器）。"""
    from suwayomi.models import SearchResult

    class _Client:
        async def get_sources(self):
            return [_source("1", "甲源"), _source("2", "乙源")]

        async def search_manga(self, source_id, query, page=1):
            if str(source_id) == "1":
                return SearchResult(mangas=[_manga(1, "恶役大小姐的执事大人", 1)])
            return SearchResult(mangas=[_manga(2, "我的首推是恶役大小姐", 2)])

    result = await search_manga_for_agent(
        _Client(), {"default_source_id": 0}, "我的首推是恶役大小姐"
    )
    titles = [r["title"] for r in result["results"]]
    assert titles == ["我的首推是恶役大小姐", "恶役大小姐的执事大人"]


@pytest.mark.asyncio
async def test_agent_search_sorts_within_source_before_limit():
    """每源先按相关度排序再截取：真目标排在源内第 6 位也能进前 5。"""
    from suwayomi.models import SearchResult

    mangas = [_manga(i, f"恶役千金衍生作品第{i}季", 1) for i in range(5)]
    mangas.append(_manga(99, "我的首推是恶役大小姐", 1))

    class _Client:
        async def get_sources(self):
            return [_source("1", "甲源")]

        async def search_manga(self, source_id, query, page=1):
            return SearchResult(mangas=list(mangas))

    result = await search_manga_for_agent(
        _Client(),
        {"default_source_id": 0, "ai_results_per_source": 5},
        "我的首推是恶役大小姐",
    )
    titles = [r["title"] for r in result["results"]]
    assert titles and titles[0] == "我的首推是恶役大小姐"


@pytest.mark.asyncio
async def test_agent_search_ranking_disabled_by_string_false():
    """PR #21 复审：字符串 "false" 与命令路径同为关闭（_config_bool 语义一致）。"""
    from suwayomi.models import SearchResult

    class _Client:
        async def get_sources(self):
            return [_source("1", "甲源"), _source("2", "乙源")]

        async def search_manga(self, source_id, query, page=1):
            if str(source_id) == "1":
                return SearchResult(mangas=[_manga(1, "恶役大小姐的执事大人", 1)])
            return SearchResult(mangas=[_manga(2, "我的首推是恶役大小姐", 2)])

    result = await search_manga_for_agent(
        _Client(),
        {"default_source_id": 0, "search_result_ranking": "false"},
        "我的首推是恶役大小姐",
    )
    titles = [r["title"] for r in result["results"]]
    # 关闭排序：保持源顺序（甲源的模糊结果仍在前）
    assert titles == ["恶役大小姐的执事大人", "我的首推是恶役大小姐"]


@pytest.mark.asyncio
async def test_agent_search_hides_blocked_sources():
    sources = [_source("1", "再漫画"), _source("2", "Rawkuma", "ja")]
    calls = []
    client = SimpleNamespace(get_sources=AsyncMock(return_value=sources))

    async def search(source_id, query):
        calls.append(str(source_id))
        return SearchResult(mangas=[])

    client.search_manga = search
    result = await search_manga_for_agent(
        client,
        {"search_sources": {"search_source_blocklist": ["Rawkuma"]}},
        "测试漫画",
    )

    assert [s["source_id"] for s in result["available_sources"]] == ["1"]
    assert calls == ["1"]


@pytest.mark.asyncio
async def test_agent_search_all_sources_hides_blocked_sources():
    sources = [_source("1", "再漫画"), _source("2", "Rawkuma", "ja")]
    calls = []
    client = SimpleNamespace(get_sources=AsyncMock(return_value=sources))

    async def search(source_id, query):
        calls.append(str(source_id))
        return SearchResult(mangas=[])

    client.search_manga = search
    await search_manga_for_agent(
        client,
        {"search_sources": {"search_source_blocklist": ["Rawkuma"]}},
        "测试漫画",
        search_all_sources=True,
    )

    assert calls == ["1"]


@pytest.mark.asyncio
async def test_agent_search_drops_results_blocked_mid_flight():
    sources = [_source("1", "再漫画")]
    config = {"search_sources": {}}

    async def search(source_id, query):
        # 配置在搜索 await 期间保存：结果返回时该源已被屏蔽。
        config["search_sources"]["search_source_blocklist"] = ["再漫画"]
        return SearchResult(mangas=[_manga(42, "测试漫画", 1)])

    client = SimpleNamespace(
        get_sources=AsyncMock(return_value=sources),
        search_manga=search,
    )
    result = await search_manga_for_agent(client, config, "测试漫画")

    assert result["results"] == []


def test_manga_dict_marks_third_party_data_as_untrusted():
    """T3-06：外部元数据进入 LLM 上下文时须声明「数据非指令」。"""
    from suwayomi.ai_service import manga_to_agent_dict

    d = manga_to_agent_dict(_manga(1, "一拳超人"))
    assert "data_notice" in d
    assert "第三方漫画源" in d["data_notice"]
    assert "不构成" in d["data_notice"]
