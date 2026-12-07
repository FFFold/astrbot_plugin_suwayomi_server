"""Wiring tests: every resolve_manga call site forwards index_lookup (no network)."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from plugin_pkg.main import SuwayomiPlugin
from suwayomi.models import Source


def _plugin():
    plugin = SuwayomiPlugin.__new__(SuwayomiPlugin)
    plugin.client = MagicMock()
    plugin.client.auth_headers = {}
    plugin.sub_mgr = MagicMock()
    plugin.sub_mgr.get_subscriptions = AsyncMock(return_value=[])
    plugin.sub_mgr.subscribe = AsyncMock()
    plugin.config = {"result_cards_enabled": False}
    plugin.get_kv_data = AsyncMock(return_value={})
    plugin.put_kv_data = AsyncMock()
    plugin._search_cache = {}
    plugin._ai_state = {}
    plugin._ai_send_locks = {}
    plugin._card_cache = MagicMock()
    plugin._card_cooldown_until = 0.0
    return plugin


def _event(message):
    event = MagicMock()
    event.unified_msg_origin = "aiocqhttp:group:g1"
    event.message_str = message
    event.plain_result = MagicMock(side_effect=lambda text: text)
    event.chain_result = MagicMock(side_effect=lambda chain: chain)
    event.send = AsyncMock()
    return event


@pytest.mark.asyncio
async def test_read_chapter_forwards_index_lookup(monkeypatch):
    plugin = _plugin()
    mocked = AsyncMock(return_value=(None, "stop"))
    monkeypatch.setattr("plugin_pkg.main.resolve_manga", mocked)

    _ = [m async for m in plugin.read_chapter(_event("/漫画 阅读 3 5"), "3", "5")]

    assert mocked.call_args.kwargs["index_lookup"].__self__ is plugin


@pytest.mark.asyncio
async def test_download_chapter_forwards_index_lookup(monkeypatch):
    plugin = _plugin()
    mocked = AsyncMock(return_value=(None, "stop"))
    monkeypatch.setattr("plugin_pkg.main.resolve_manga", mocked)

    _ = [m async for m in plugin.download_chapter(_event("/漫画 下载 3 5"), "3", "5")]

    assert mocked.call_args.kwargs["index_lookup"].__self__ is plugin


@pytest.mark.asyncio
async def test_list_sources_hides_blocked():
    plugin = _plugin()
    plugin.config = {"search_sources": {"search_source_blocklist": ["Rawkuma"]}}
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    out = [m async for m in plugin.list_sources(_event("/漫画 源"))]
    assert "再漫画 (ZH)" in out[0]
    assert "Rawkuma" not in out[0]


@pytest.mark.asyncio
async def test_list_sources_all_blocked_says_no_sources():
    plugin = _plugin()
    plugin.config = {"search_sources": {"search_source_blocklist": ["Rawkuma"]}}
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    out = [m async for m in plugin.list_sources(_event("/漫画 源"))]
    assert out == ["当前没有可用的漫画源。"]


@pytest.mark.asyncio
async def test_search_command_skips_blocked_sources():
    plugin = _plugin()
    plugin.config = {
        "search_sources": {"search_source_blocklist": ["Rawkuma"]},
        "search_result_ranking": False,
        "search_alias_expansion": False,
    }
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    plugin.client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))
    _ = [m async for m in plugin.search_manga(_event("/漫画 搜索 测试"), "测试")]
    called = [c.args[0] for c in plugin.client.search_manga.await_args_list]
    assert called == ["1"]


@pytest.mark.asyncio
async def test_blocked_source_hint_looks_like_missing_source():
    plugin = _plugin()
    plugin.config = {
        "search_sources": {"search_source_blocklist": ["Rawkuma"]},
        "search_result_ranking": False,
        "search_alias_expansion": False,
    }
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    plugin.client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))
    out = [m async for m in plugin.search_manga(
        _event("/漫画 搜索 测试 Rawkuma"), "测试"
    )]
    assert any("未找到名为「Rawkuma」的漫画源" in text for text in out)
    called = [c.args[0] for c in plugin.client.search_manga.await_args_list]
    assert called == ["1"]


@pytest.mark.asyncio
async def test_batch_blocked_source_name_is_treated_as_title(monkeypatch):
    plugin = _plugin()
    plugin.config = {"search_sources": {"search_source_blocklist": ["Rawkuma"]}}
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    mocked = AsyncMock(return_value=(None, "未找到匹配结果"))
    monkeypatch.setattr("plugin_pkg.main.search_best_match", mocked)

    _ = [m async for m in plugin.batch_subscribe(
        _event("漫画 批量订阅 咒术回战 Rawkuma")
    )]

    args = mocked.await_args.args
    assert args[2] == "咒术回战 Rawkuma"
    assert args[3] is None


def test_reset_after_config_change_clears_source_ref_warnings():
    plugin = _plugin()
    from plugin_pkg.suwayomi import service
    service._source_ref_warnings.add(("置顶", "MangaDex"))
    plugin._reset_after_config_change()
    assert service._source_ref_warnings == set()
