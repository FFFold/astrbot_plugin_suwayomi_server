"""Unit tests for suwayomi/cards.py (no network)."""
import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import plugin_pkg.utils.downloader as downloader_mod
import plugin_pkg.utils.pusher as pusher_mod
import pytest
from plugin_pkg.suwayomi.cards import (
    CARD_TEMPLATE,
    SYNOPSIS_MAX_CHARS,
    CardCache,
    clean_description,
    build_batch_card,
    build_chapter_card,
    build_search_card,
    build_subscribe_confirm_card,
    build_subscriptions_card,
    build_update_card,
    embed_covers,
    render_card,
    render_card_cached,
    resolve_cover_url,
)
from plugin_pkg.suwayomi.chapter_view import ChapterLine


def _manga(title="咒术回战", status="ONGOING", thumbnail="/api/v1/manga/1/thumbnail"):
    return {"title": title, "status": status, "thumbnail_url": thumbnail}


def test_build_search_card_escapes_and_numbers_rows():
    data = build_search_card(
        [
            {"index": 1, "title": "咒术回战", "status": "ONGOING", "source": "拷贝漫画", "thumbnail_url": "/a"},
            {"index": 2, "title": "鬼灭<之刃", "status": "COMPLETED", "source": "拷贝漫画", "thumbnail_url": "/b"},
        ],
        subtitle="拷贝漫画 · 2 条",
        footer="回复「漫画 订阅 <编号>」订阅",
    )
    assert data["card_type"] == "search"
    assert data["rows"][0]["index"] == 1
    assert data["rows"][0]["detail"] == "连载中 · 拷贝漫画"
    assert data["rows"][1]["title"] == "鬼灭&lt;之刃"
    assert data["footer"] == "回复「漫画 订阅 &lt;编号&gt;」订阅"
    # thumbnail_url 原样保留供 embed_covers 使用
    assert data["rows"][0]["thumbnail_url"] == "/a"


def test_build_subscribe_confirm_card():
    data = build_subscribe_confirm_card(
        {"title": "鬼灭之刃", "status": "COMPLETED", "thumbnail_url": "/c",
         "description": "大正年间，恶鬼横行。"},
        source_name="拷贝漫画",
    )
    assert data["card_type"] == "confirm"
    assert data["title"] == "鬼灭之刃"
    assert data["status"] == "已完结"
    assert data["status_class"] == "status-completed"
    assert "ID" in data["meta"] and "拷贝漫画" in data["meta"]
    assert data["synopsis"] == "大正年间，恶鬼横行。"


def test_clean_description_strips_html_and_whitespace():
    raw = "<p>  少年<b>吞下了</b>诅咒的手指，\n踏上讨伐&amp;之路。  </p>"
    assert clean_description(raw) == "少年吞下了诅咒的手指， 踏上讨伐&之路。"


def test_clean_description_strips_extension_metadata():
    raw = (
        "👁 808,601 · 🔖 11,087\n\n"
        "大正年间，恶鬼横行。\n\n"
        "**Alternative Names:**\n- 鬼灭之刃"
    )
    assert clean_description(raw) == "大正年间，恶鬼横行。"


def test_clean_description_truncates_with_ellipsis():
    text = "字" * 500
    cleaned = clean_description(text, max_chars=100)
    assert cleaned == "字" * 100 + "…"


def test_clean_description_uses_default_max_chars_truncation():
    text = "字" * (SYNOPSIS_MAX_CHARS + 50)
    cleaned = clean_description(text)
    # 默认按 SYNOPSIS_MAX_CHARS 截断并追加省略号
    assert len(cleaned) == SYNOPSIS_MAX_CHARS + 1
    assert cleaned.endswith("…")
    assert cleaned[:-1] == "字" * SYNOPSIS_MAX_CHARS


def test_card_template_no_hint_class_remains():
    # .hint 已被 .synopsis 取代，模板中不应残留任何 class="hint" 或 .hint 样式，
    # 防止搜索/批量/订阅等变体出现未样式化的提示块（视觉回归）。
    assert "class=\"hint\"" not in CARD_TEMPLATE
    assert ".hint" not in CARD_TEMPLATE


def test_clean_description_empty_and_none():
    assert clean_description(None) == ""
    assert clean_description("   ") == ""
    assert clean_description("abc", max_chars=0) == ""


def test_clean_description_removes_script_and_style_bodies():
    raw = "简介<script>alert(1)</script>正文<style>.x{color:red}</style>后续"
    assert clean_description(raw) == "简介 正文 后续"


def test_build_subscribe_confirm_card_escapes_unescaped_tags():
    # &lt;script&gt; 是源里的 HTML 实体，清洗会反转义为 <script>，再经 html.escape 转义回文本
    data = build_subscribe_confirm_card(
        {"title": "T", "status": "ONGOING",
         "description": "前文&lt;script&gt;alert(1)&lt;/script&gt;后文"},
        source_name="",
    )
    assert "<script>" not in data["synopsis"]
    assert "&lt;script&gt;" in data["synopsis"]


def test_build_subscribe_confirm_card_without_description_has_empty_synopsis():
    data = build_subscribe_confirm_card(
        {"title": "T", "status": "ONGOING", "thumbnail_url": "/c"},
        source_name="",
    )
    assert data["synopsis"] == ""


def test_build_update_card_without_description_has_empty_synopsis():
    data = build_update_card(
        [{"title": "T", "status": "ONGOING", "chapters": ["#1"], "thumbnail_url": "/d"}],
        heading="📢 更新",
    )
    assert data["items"][0]["synopsis"] == ""


def test_build_update_card_multi():
    data = build_update_card(
        [
            {"title": "咒术回战", "status": "ONGOING", "chapters": ["#251 新的一页", "#252 决战"],
             "description": "吞下了诅咒的手指，少年踏上讨伐之路。", "thumbnail_url": "/d"},
            {"title": "鬼灭之刃", "status": "COMPLETED", "chapters": ["#205"],
             "description": "大正年间，恶鬼横行。", "thumbnail_url": "/e"},
        ],
        heading="📢 2 部漫画更新了",
    )
    assert data["heading"] == "📢 2 部漫画更新了"
    assert data["items"][0]["status"] == "连载中"
    assert data["items"][1]["status_class"] == "status-completed"
    assert data["items"][0]["chapters"][0] == "#251 新的一页"
    assert data["items"][0]["synopsis"] == "吞下了诅咒的手指，少年踏上讨伐之路。"
    assert data["items"][1]["synopsis"] == "大正年间，恶鬼横行。"


def test_build_subscriptions_card():
    data = build_subscriptions_card([
        {"title": "咒术回战", "detail": "连载中 - 拷贝漫画 · 🔔 推送开 · ID: 1", "thumbnail_url": "/a"},
    ])
    assert data["card_type"] == "subscriptions"
    assert data["rows"][0]["title"] == "咒术回战"


def test_build_batch_card_marks():
    data = build_batch_card(
        [
            {"status": "ok", "title": "咒术回战", "detail": "连载中 - 拷贝漫画", "thumbnail_url": "/f"},
            {"status": "exists", "title": "鬼灭之刃", "detail": "已完结 - 拷贝漫画（已订阅）", "thumbnail_url": "/g"},
            {"status": "fail", "title": "海贼王", "detail": "未找到匹配结果", "thumbnail_url": None},
        ],
        summary="1 新增, 1 已存在, 1 失败",
    )
    icons = {row["icon"] for row in data["rows"]}
    assert icons == {"✓", "⏭", "✕"}
    assert {row["mark_class"] for row in data["rows"]} == {"mark-ok", "mark-skip", "mark-fail"}
    assert data["rows"][2]["thumbnail_url"] is None


def test_build_chapter_card_renders_first_page_header():
    data = build_chapter_card(
        {"title": "咒术回战", "cover_data_url": "x", "meta": "拷贝漫画 · 共 3 话",
         "tags": [{"text": "最近更新 第3话", "class": "status-default"}],
         "description": "吞下了诅咒的手指。"},
        [ChapterLine("line", "#1 第1话", "", 1)],
        1, 1,
    )
    assert data["is_continuation"] is False
    assert data["meta"] == "拷贝漫画 · 共 3 话"
    assert data["tags"][0]["text"] == "最近更新 第3话"
    assert data["synopsis"] == "吞下了诅咒的手指。"
    assert len(data["chunks"]) == 3


def test_build_chapter_card_renders_continuation_head():
    data = build_chapter_card({"title": "X", "cover_data_url": None},
                              [ChapterLine("line", "#1")], 2, 3)
    assert data["is_continuation"] is True
    assert data["continuation"] == "章节续 (2/3)"


def test_build_chapter_card_normalizes_tags():
    data = build_chapter_card(
        {"title": "X", "cover_data_url": None,
         "tags": [{"text": "最近更新 番外8", "class": "status-ongoing"}, "连载中"]},
        [], 1, 1,
    )
    assert data["tags"][0] == {"text": "最近更新 番外8", "class": "status-ongoing"}
    assert data["tags"][1] == {"text": "连载中", "class": "status-default"}


def test_build_chapter_card_marks_group_and_ghost_rows():
    page = [
        ChapterLine("group", "连载", "95 话 · 更新 11-28", group="连载"),
        ChapterLine("line", "#1 第1话", "", 1, "连载"),
        ChapterLine("group", "单行本", "10 话 · 更新 07-19", group="单行本"),
        ChapterLine("line", "#1 第1卷", "", 2, "单行本"),
    ]
    data = build_chapter_card({"title": "X", "cover_data_url": None}, page, 1, 1)
    rows = [row for col in data["chunks"] for row in col]
    groups = [row for row in rows if row["group"]]
    assert [row["main"] for row in groups] == ["▼ 连载", "▼ 单行本"]
    assert groups[0]["meta"] == "95 话 · 更新 11-28"


def test_build_chapter_card_escapes_and_keeps_id():
    page = [ChapterLine("line", "#1 <b>x</b>", "(ID:7)", 7)]
    data = build_chapter_card({"title": "X", "cover_data_url": None}, page, 1, 1)
    row = data["chunks"][0][0]
    assert row["main"] == "#1 &lt;b&gt;x&lt;/b&gt;"
    assert row["meta"] == "(ID:7)"


def test_split_page_columns_keeps_reading_order():
    page = [ChapterLine("line", f"#{i} 第{i}话", "", i) for i in range(1, 7)]
    data = build_chapter_card({"title": "X", "cover_data_url": None}, page, 1, 1)
    flat = [row["main"] for col in data["chunks"] for row in col]
    assert flat == [f"#{i} 第{i}话" for i in range(1, 7)]
    assert len(data["chunks"]) == 3


def test_build_chapter_card_ghost_on_column_continuation():
    page = [ChapterLine("group", "连载", "95 话 · 更新 11-28", group="连载")] + [
        ChapterLine("line", f"#{i} 第{i}话", "", i, "连载") for i in range(1, 13)
    ]
    data = build_chapter_card({"title": "X", "cover_data_url": None}, page, 1, 1)
    ghosts = [row for col in data["chunks"] for row in col if row["ghost"]]
    assert len(ghosts) == 2
    assert all(row["main"] == "连载（续）" for row in ghosts)
    assert data["chunks"][1][0]["ghost"] is True


def test_split_page_columns_never_ends_column_with_real_band():
    from plugin_pkg.suwayomi.cards import _split_page_columns

    page = []
    for name, size, start in (("A", 36, 1), ("B", 15, 37), ("C", 13, 52), ("D", 46, 65)):
        page.append(ChapterLine("group", name, "N 话", group=name))
        page.extend(
            ChapterLine("line", f"#{i} 第{i}话", "", i, name)
            for i in range(start, start + size)
        )
    cols = _split_page_columns(page)
    for col in cols[:-1]:
        assert col
        assert not (col[-1]["group"] and not col[-1]["ghost"])


class FakeClient:
    def __init__(self):
        self.server_url = "http://localhost:4567"
        self.auth_headers = {"Authorization": "Bearer tok"}

    def build_image_url(self, rel):
        return f"{self.server_url}{rel}"


def _pillow_cover(path):
    from PIL import Image
    img = Image.new("RGB", (300, 400), (200, 100, 50))
    img.save(path, format="JPEG")
    return path


def test_resolve_cover_url_relative_uses_auth():
    client = FakeClient()
    url, headers = resolve_cover_url(client, "/api/v1/manga/1/thumbnail")
    assert url == "http://localhost:4567/api/v1/manga/1/thumbnail"
    assert headers == {"Authorization": "Bearer tok"}


def test_resolve_cover_url_same_origin_absolute_uses_auth():
    client = FakeClient()
    url, headers = resolve_cover_url(
        client, "http://localhost:4567/api/v1/manga/1/thumbnail"
    )
    assert url == "http://localhost:4567/api/v1/manga/1/thumbnail"
    assert headers == {"Authorization": "Bearer tok"}


def test_resolve_cover_url_cross_origin_port_no_auth():
    client = FakeClient()
    url, headers = resolve_cover_url(client, "https://cdn.example.com:8443/c.jpg")
    assert url == "https://cdn.example.com:8443/c.jpg"
    assert headers is None


def test_resolve_cover_url_rejects_cross_origin_loopback():
    """SSRF 防护：同主机不同端口的环回地址属于第三方目标，拒绝请求。"""
    client = FakeClient()
    url, headers = resolve_cover_url(
        client, "http://localhost:4568/api/v1/manga/1/thumbnail"
    )
    assert url is None
    assert headers is None


def test_resolve_cover_url_external_no_auth():
    client = FakeClient()
    url, headers = resolve_cover_url(client, "https://cdn.example.com/c.jpg")
    assert url == "https://cdn.example.com/c.jpg"
    assert headers is None


def test_resolve_cover_url_none():
    client = FakeClient()
    assert resolve_cover_url(client, None) == (None, None)


@patch.object(downloader_mod, "download_images", new_callable=AsyncMock)
@patch.object(pusher_mod, "schedule_cleanup")
@pytest.mark.asyncio
async def test_embed_covers_success(mock_cleanup, mock_download, tmp_path):
    cover = tmp_path / "cover.jpg"
    _pillow_cover(str(cover))
    mock_download.return_value = ([str(cover), str(cover)], tmp_path)
    client = FakeClient()
    items = [{"title": "A", "thumbnail_url": "/a"}, {"title": "B", "thumbnail_url": "/b"}]
    result = await embed_covers(client, items, custom_tmp="", retries=3, concurrency=2)
    assert len(result) == 2
    assert result[0]["cover_data_url"].startswith("data:image/jpeg;base64,")
    assert result[1]["cover_data_url"].startswith("data:image/jpeg;base64,")
    assert "thumbnail_url" not in result[0]
    mock_cleanup.assert_called_once()


@patch.object(downloader_mod, "download_images", new_callable=AsyncMock)
@patch.object(pusher_mod, "schedule_cleanup")
@pytest.mark.asyncio
async def test_embed_covers_runs_compression_off_event_loop(mock_cleanup, mock_download, tmp_path, monkeypatch):
    """封面压缩必须离开事件循环线程：压图期间同步执行会卡住整个机器人。"""
    cover = tmp_path / "cover.jpg"
    _pillow_cover(str(cover))
    mock_download.return_value = ([str(cover)], tmp_path)

    import plugin_pkg.suwayomi.cards as cards_mod
    real_compress = cards_mod._cover_data_url
    loop_thread = threading.get_ident()
    seen_threads: list[int] = []

    def spy(path):
        seen_threads.append(threading.get_ident())
        return real_compress(path)

    monkeypatch.setattr(cards_mod, "_cover_data_url", spy)

    result = await embed_covers(FakeClient(), [{"title": "A", "thumbnail_url": "/a"}], retries=1)

    assert len(seen_threads) == 1
    assert all(t != loop_thread for t in seen_threads), (
        "封面压缩在事件循环线程内同步执行，会阻塞所有消息处理"
    )
    assert result[0]["cover_data_url"].startswith("data:image/jpeg;base64,")


@patch.object(downloader_mod, "download_images", new_callable=AsyncMock)
@patch.object(pusher_mod, "schedule_cleanup")
@pytest.mark.asyncio
async def test_embed_covers_partial_failure_placeholder(mock_cleanup, mock_download):
    mock_download.return_value = (["/missing.jpg", ""], MagicMock())
    client = FakeClient()
    result = await embed_covers(client, [{"title": "A", "thumbnail_url": "/a"}], retries=3)
    assert result[0]["cover_data_url"] is None


@patch.object(downloader_mod, "download_images", new_callable=AsyncMock)
@patch.object(pusher_mod, "schedule_cleanup")
@pytest.mark.asyncio
async def test_embed_covers_download_error_no_raise(mock_cleanup, mock_download):
    mock_download.side_effect = OSError("boom")
    client = FakeClient()
    items = [{"title": "A", "thumbnail_url": "/a"}, {"title": "B", "thumbnail_url": "/b"}]
    result = await embed_covers(client, items, retries=3)
    assert all(item["cover_data_url"] is None for item in result)


@patch.object(downloader_mod, "download_images", new_callable=AsyncMock)
@patch.object(pusher_mod, "schedule_cleanup")
@pytest.mark.asyncio
async def test_embed_covers_skips_download_when_no_thumbnail(mock_cleanup, mock_download):
    client = FakeClient()
    items = [{"title": "A", "thumbnail_url": None}, {"title": "B", "thumbnail_url": ""}]
    result = await embed_covers(client, items, retries=3)
    assert result[0]["cover_data_url"] is None
    assert result[1]["cover_data_url"] is None
    mock_download.assert_not_called()
    mock_cleanup.assert_not_called()


def test_embed_covers_bad_image_no_raise(tmp_path):
    from plugin_pkg.suwayomi.cards import _cover_data_url
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")
    assert _cover_data_url(str(bad)) is None


@pytest.mark.asyncio
async def test_render_card_returns_path():
    captured = {}

    async def fake_html_render(tmpl, data, return_url, options):
        captured["options"] = options
        return "/tmp/card.jpg"

    path = await render_card(fake_html_render, {"card_type": "search"}, timeout=10)
    assert path == "/tmp/card.jpg"
    # 高清输出：880px 画布 × 1.8 设备像素比 → 约 1584px 物理像素，手机 2x/3x 屏文字不糊
    assert captured["options"]["viewport_width"] == 880
    assert captured["options"]["device_scale_factor_level"] == "ultra"
    assert captured["options"]["quality"] == 95
    # 视口高度小于内容高度，避免 scrollHeight 被默认 720 撑高导致底部空白
    assert captured["options"]["viewport_height"] == 100


@pytest.mark.asyncio
async def test_render_card_failure_returns_none():
    async def boom(tmpl, data, return_url, options):
        raise RuntimeError("endpoint down")

    assert await render_card(boom, {"card_type": "search"}, timeout=10) is None


@pytest.mark.asyncio
async def test_render_card_timeout_returns_none():
    async def slow(tmpl, data, return_url, options):
        await asyncio.sleep(5)

    assert await render_card(slow, {"card_type": "search"}, timeout=0.01) is None


def test_card_cache_hit_and_miss():
    cache = CardCache(ttl=600)
    data = {"card_type": "search", "rows": []}
    assert cache.get(data) is None
    cache.put(data, "/a")
    assert cache.get(data) == "/a"
    assert cache.get({"card_type": "search", "rows": [1]}) is None


def test_card_cache_ttl_expiry():
    cache = CardCache(ttl=10)
    data = {"card_type": "search"}
    cache.put(data, "/a", now=100)
    assert cache.get(data, now=105) == "/a"
    assert cache.get(data, now=111) is None


def test_card_cache_key_ignores_key_order():
    cache = CardCache()
    cache.put({"a": 1, "b": 2}, "/x")
    assert cache.get({"b": 2, "a": 1}) == "/x"


def test_card_cache_max_entries_evicts_oldest():
    cache = CardCache(ttl=600, max_entries=2)
    cache.put({"k": 1}, "/1", now=1)
    cache.put({"k": 2}, "/2", now=2)
    cache.put({"k": 3}, "/3", now=3)
    assert cache.get({"k": 1}, now=4) is None
    assert cache.get({"k": 2}, now=4) == "/2"


def test_card_cache_clear_drops_all_entries():
    cache = CardCache(ttl=600)
    cache.put({"k": 1}, "/1")
    cache.put({"k": 2}, "/2")

    cache.clear()

    assert cache.get({"k": 1}) is None
    assert cache.get({"k": 2}) is None
    assert cache._data == {}


@pytest.mark.asyncio
async def test_render_card_cached_skips_render_on_hit():
    cache = CardCache(ttl=600)
    calls = 0

    async def fake_html_render(tmpl, data, return_url, options):
        nonlocal calls
        calls += 1
        return "/tmp/card.jpg"

    data = {"card_type": "search"}
    first = await render_card_cached(cache, fake_html_render, data, timeout=10)
    second = await render_card_cached(cache, fake_html_render, data, timeout=10)
    assert first == second == "/tmp/card.jpg"
    assert calls == 1
