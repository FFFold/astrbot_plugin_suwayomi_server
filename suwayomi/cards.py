"""Render command results as HTML cards via AstrBot's remote T2I service.

The HTML template is rendered by the remote T2I endpoint (Jinja2 natively),
so this module only prepares data and never renders locally. All pure data
preparation lives here for testability; network work (cover download) is
delegated to utils.downloader via ``embed_covers``.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import math
import re
import time
from typing import TYPE_CHECKING, Any

from astrbot.api import logger

from . import PLUGIN_NAME
from .chapter_view import ChapterLine, line_weight
from .description import extract_synopsis
from .service import STATUS_EMOJI

if TYPE_CHECKING:
    pass

# 模板按 880 CSS 宽设计（所有尺寸为 440 设计的 2 倍），配合
# device_scale_factor_level=ultra(1.8) 输出约 1584px 物理像素宽，
# 手机 2x/3x 屏上文字与封面保持锐利。
CARD_WIDTH = 880
COVER_WIDTH = 320
# 卡片上的简介按纯文本展示，最多保留这么多字符（配合 CSS 行数钳制）。
SYNOPSIS_MAX_CHARS = 150

_PLUGIN_NAME = PLUGIN_NAME

_HTML_TAG_RE = re.compile(r"<[^>]*>")
# 段落类标签替换为空格（保留文字间隔），其余 inline 标签直接删除。
_BLOCK_TAG_RE = re.compile(
    r"<\s*(?:br|/?p|/?div|/?li|/?section|/?article|/?h[1-6]|/?ul|/?ol|/?blockquote)\b[^>]*>",
    re.IGNORECASE,
)
# script/style 整块删除（仅标签剥离会残留其可见文本）。
# 内容长度上限 4096 字符：既避免超大文本上的灾难回溯，也防止畸形/嵌套
# 标签意外跨越过长内容（剩余闭合标签若未命中，后续 _HTML_TAG_RE 仍会兜底剥除）。
_SCRIPT_STYLE_RE = re.compile(
    r"<\s*(script|style)\b[^>]*>.{0,4096}?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)


def clean_description(text: Any, max_chars: int = SYNOPSIS_MAX_CHARS) -> str:
    """Normalize a Suwayomi manga ``description`` into a plain single-line string.

    Suwayomi 源的简介常带 HTML 标签/实体与换行；渲染进 T2I 卡片前统一
    去除整块 script/style、其余标签、反转义实体并折叠空白，最后按字符数
    截断，避免巨大简介撑爆卡片。
    """
    if not text or max_chars <= 0:
        return ""
    extracted = extract_synopsis(text)
    if not extracted:
        return ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", extracted)
    cleaned = _BLOCK_TAG_RE.sub(" ", cleaned)
    cleaned = _HTML_TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "…"
    return cleaned


def _status_pill_class(status: str) -> str:
    if status == "ONGOING":
        return "status-ongoing"
    if status in ("COMPLETED", "PUBLISHING_FINISHED"):
        return "status-completed"
    return "status-default"


CARD_TEMPLATE = """
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: "Smiley Sans","LXGW WenKai","Noto Sans CJK SC","HarmonyOS Sans SC","MiSans","PingFang SC","Microsoft YaHei",sans-serif;
         background:#e9ecf3; padding:28px 28px 36px; color:#1a1d29; }
  .title { font-size:34px; font-weight:700; margin-bottom:20px; }
  .title .sub { font-size:24px; color:#8a8f9d; font-weight:400; }
  .card { background:#fff; border-radius:20px; padding:16px 20px; display:flex;
          align-items:center; gap:20px; box-shadow:0 2px 6px rgba(0,0,0,.05); }
  .card + .card { margin-top:16px; }
  .cover { border-radius:10px; object-fit:cover; flex-shrink:0; background:#e4e6ec; }
  .cover-placeholder { display:flex; align-items:center; justify-content:center;
                       color:#b0b5c3; font-size:32px; }
  .badge { min-width:40px; height:40px; border-radius:50%; background:#4f7cff;
           color:#fff; font-size:24px; font-weight:600; display:flex;
           align-items:center; justify-content:center; flex-shrink:0; }
  .mark { min-width:40px; height:40px; border-radius:50%; color:#fff; font-size:24px;
          display:flex; align-items:center; justify-content:center; flex-shrink:0; }
  .mark-ok { background:#3ecf6a; }
  .mark-skip { background:#f2b33d; }
  .mark-fail { background:#ef5350; }
  .body { flex:1; min-width:0; }
  .body .name { font-size:30px; font-weight:600; white-space:nowrap; overflow:hidden;
                text-overflow:ellipsis; }
  .body .meta { font-size:24px; color:#8a8f9d; margin-top:4px; }
  .footer { font-size:24px; color:#8a8f9d; text-align:center; margin-top:20px; }
  .chip { display:inline-block; background:#eef3ff; color:#4f7cff; font-size:24px;
          padding:6px 16px; border-radius:12px; margin:6px 6px 0 0; }
  .manga-card { background:#fff; border-radius:24px; padding:24px; display:flex;
                gap:24px; box-shadow:0 2px 6px rgba(0,0,0,.05); }
  .manga-card + .manga-card { margin-top:16px; }
  .manga-cover { border-radius:12px; object-fit:cover; flex-shrink:0; background:#e4e6ec; }
  .manga-body { flex:1; min-width:0; display:flex; flex-direction:column; }
  .manga-name { font-size:30px; font-weight:700; }
  .status-pill { font-size:20px; padding:2px 12px; border-radius:40px; margin-left:4px;
                 vertical-align:2px; }
  .status-ongoing { background:#eef3ff; color:#4f7cff; }
  .status-completed { background:#eef5ec; color:#3e9c4f; }
  .status-default { background:#f2f3f7; color:#6b7180; }
  .synopsis { font-size:24px; color:#5a5f6e; line-height:1.55; margin-top:14px;
              display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical;
              overflow:hidden; word-break:break-word; }
  .synopsis.compact { -webkit-line-clamp:2; }
  .cols { display:flex; gap:16px; margin-top:16px; }
  .col { flex:1; background:#fff; border-radius:16px; padding:16px; font-family:"Smiley Sans","LXGW WenKai","Noto Sans CJK SC","Noto Sans Mono CJK SC",Consolas,monospace;
         font-size:24px; color:#3a3f4b; line-height:1.8; overflow:hidden; }
  .row-main { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .row-id { color:#8a8f9d; font-size:20px; line-height:1.5; }
  .row-group { background:#eef3ff; border-radius:8px; padding:4px 10px; margin:12px 0 8px; }
  .row-group.ghost { background:transparent; padding:0 0 4px; margin:0 0 6px;
                     border-bottom:1px dashed #c9d4ea; }
  .row-group .g-name { font-size:23px; font-weight:700; color:#4f7cff;
                       white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .row-group .g-meta { font-size:18px; color:#7c86a2; line-height:1.4;
                       white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .row-group.ghost .g-name { font-size:21px; color:#8a94ac; font-weight:600; }
  .col > .row-group:first-child { margin-top:0; }
  .mini-head { display:flex; align-items:center; gap:20px; background:#fff; border-radius:20px;
               padding:16px 24px; box-shadow:0 2px 6px rgba(0,0,0,.05); }
  .mini-title { font-size:28px; font-weight:700; }
  .mini-title .cont { font-size:22px; color:#8a8f9d; font-weight:400; }
</style>

<body>
{% if card_type == "search" %}
  <div class="title">🔍 搜索结果 <span class="sub">（{{ subtitle }}）</span></div>
  {% for row in rows %}
  <div class="card">
    <div class="badge">{{ row.index }}</div>
    {% if row.cover_data_url %}
      <img class="cover" style="width:88px;height:120px" src="{{ row.cover_data_url }}">
    {% else %}
      <div class="cover cover-placeholder" style="width:88px;height:120px">?</div>
    {% endif %}
    <div class="body">
      <div class="name">{{ row.title }}</div>
      <div class="meta">{{ row.detail }}</div>
    </div>
  </div>
  {% endfor %}
  <div class="footer">{{ footer }}</div>

{% elif card_type == "confirm" %}
  <div class="manga-card">
    {% if cover_data_url %}
      <img class="manga-cover" style="width:240px;height:336px" src="{{ cover_data_url }}">
    {% else %}
      <div class="manga-cover cover-placeholder" style="width:240px;height:336px">?</div>
    {% endif %}
    <div class="manga-body">
      <div style="font-size:44px;font-weight:700">✅ 订阅成功</div>
      <div style="font-size:32px;font-weight:600;margin-top:12px">{{ title }}</div>
      <div class="meta" style="margin-top:4px">{{ meta }}</div>
      <div style="margin-top:12px"><span class="status-pill {{ status_class }}">{{ status }}</span></div>
      {% if synopsis %}<div class="synopsis">{{ synopsis }}</div>{% endif %}
    </div>
  </div>

{% elif card_type == "subscriptions" %}
  <div class="title">📋 你的订阅列表</div>
  {% for row in rows %}
  <div class="card">
    {% if row.cover_data_url %}
      <img class="cover" style="width:88px;height:120px" src="{{ row.cover_data_url }}">
    {% else %}
      <div class="cover cover-placeholder" style="width:88px;height:120px">?</div>
    {% endif %}
    <div class="body">
      <div class="name">{{ row.title }}</div>
      <div class="meta">{{ row.detail }}</div>
    </div>
  </div>
  {% endfor %}

{% elif card_type == "batch" %}
  <div class="title">📚 批量订阅完成 <span class="sub">（{{ summary }}）</span></div>
  {% for row in rows %}
  <div class="card">
    <div class="mark {{ row.mark_class }}">{{ row.icon }}</div>
    {% if row.cover_data_url %}
      <img class="cover" style="width:88px;height:120px" src="{{ row.cover_data_url }}">
    {% else %}
      <div class="cover cover-placeholder" style="width:88px;height:120px">?</div>
    {% endif %}
    <div class="body">
      <div class="name">{{ row.title }}</div>
      <div class="meta">{{ row.detail }}</div>
    </div>
  </div>
  {% endfor %}

{% elif card_type == "update" %}
  <div class="title">{{ heading }}</div>
  {% for item in items %}
  <div class="manga-card">
    {% if item.cover_data_url %}
      <img class="manga-cover" style="width:144px;height:200px" src="{{ item.cover_data_url }}">
    {% else %}
      <div class="manga-cover cover-placeholder" style="width:144px;height:200px">?</div>
    {% endif %}
    <div class="manga-body">
      <div class="manga-name">{{ item.title }}
        <span class="status-pill {{ item.status_class }}">{{ item.status }}</span>
      </div>
      <div>{% for ch in item.chapters %}<span class="chip">{{ ch }}</span>{% endfor %}</div>
      {% if item.synopsis %}<div class="synopsis compact">{{ item.synopsis }}</div>{% endif %}
    </div>
  </div>
  {% endfor %}

{% elif card_type == "chapter" %}
  {% if not is_continuation %}
  <div class="manga-card">
    {% if cover_data_url %}
      <img class="manga-cover" style="width:200px;height:280px" src="{{ cover_data_url }}">
    {% else %}
      <div class="manga-cover cover-placeholder" style="width:200px;height:280px">?</div>
    {% endif %}
    <div class="manga-body">
      <div style="font-size:34px;font-weight:700">{{ title }}</div>
      <div class="meta" style="margin-top:6px">{{ meta }}</div>
      <div style="margin-top:16px">{% for t in tags %}<span class="status-pill {{ t.class }}">{{ t.text }}</span>{% endfor %}</div>
      {% if synopsis %}<div class="synopsis">{{ synopsis }}</div>{% endif %}
    </div>
  </div>
  {% else %}
  <div class="mini-head">
    {% if cover_data_url %}
      <img class="cover" style="width:72px;height:100px" src="{{ cover_data_url }}">
    {% else %}
      <div class="cover cover-placeholder" style="width:72px;height:100px">?</div>
    {% endif %}
    <div class="mini-title">{{ title }} <span class="cont">{{ continuation }}</span></div>
  </div>
  {% endif %}
  {% if chunks %}
  <div class="cols">
    {% for col in chunks %}
    <div class="col">{% for line in col %}{% if line.group %}<div class="row-group{% if line.ghost %} ghost{% endif %}"><div class="g-name">{{ line.main }}</div>{% if line.meta %}<div class="g-meta">{{ line.meta }}</div>{% endif %}</div>{% else %}<div class="row"><div class="row-main">{{ line.main }}</div>{% if line.meta %}<div class="row-id">{{ line.meta }}</div>{% endif %}</div>{% endif %}{% endfor %}</div>
    {% endfor %}
  </div>
  {% endif %}
{% endif %}
</body>
"""


def build_search_card(rows: list[dict], subtitle: str, footer: str) -> dict:
    """rows: [{index, title, status, source, thumbnail_url}]."""
    cleaned = []
    for r in rows:
        status = STATUS_EMOJI.get(r["status"], "未知")
        cleaned.append({
            "index": r["index"],
            "title": html.escape(r["title"]),
            "detail": html.escape(f"{status} · {r['source']}"),
            "thumbnail_url": r.get("thumbnail_url"),
        })
    return {
        "card_type": "search",
        "subtitle": html.escape(subtitle),
        "rows": cleaned,
        "footer": html.escape(footer),
    }


def build_subscribe_confirm_card(manga: dict, source_name: str) -> dict:
    """manga: {id, title, status, thumbnail_url, description}."""
    status = STATUS_EMOJI.get(manga["status"], "未知")
    meta = f"ID: {manga.get('id', '?')}" + (f" · 源: {source_name}" if source_name else "")
    return {
        "card_type": "confirm",
        "title": html.escape(manga["title"]),
        "meta": html.escape(meta),
        "status": status,
        "status_class": _status_pill_class(manga["status"]),
        "synopsis": html.escape(clean_description(manga.get("description"))),
        "thumbnail_url": manga.get("thumbnail_url"),
    }


def build_update_card(items: list[dict], heading: str) -> dict:
    """items: [{title, status, chapters, description, thumbnail_url}]."""
    cleaned = []
    for it in items:
        cleaned.append({
            "title": html.escape(it["title"]),
            "status": STATUS_EMOJI.get(it.get("status", "UNKNOWN"), "未知"),
            "status_class": _status_pill_class(it.get("status", "UNKNOWN")),
            "chapters": [html.escape(c) for c in it["chapters"]],
            "synopsis": html.escape(clean_description(it.get("description"))),
            "thumbnail_url": it.get("thumbnail_url"),
        })
    return {"card_type": "update", "heading": html.escape(heading), "items": cleaned}


def build_batch_card(rows: list[dict], summary: str) -> dict:
    """rows: [{status: ok|exists|fail, title, detail, thumbnail_url}]."""
    mark_map = {"ok": ("✓", "mark-ok"), "exists": ("⏭", "mark-skip"), "fail": ("✕", "mark-fail")}
    cleaned = []
    for r in rows:
        icon, mark_class = mark_map.get(r["status"], ("✕", "mark-fail"))
        cleaned.append({
            "icon": icon,
            "mark_class": mark_class,
            "title": html.escape(r["title"]),
            "detail": html.escape(r["detail"]),
            "thumbnail_url": r.get("thumbnail_url"),
        })
    return {"card_type": "batch", "summary": html.escape(summary), "rows": cleaned}


def build_subscriptions_card(rows: list[dict]) -> dict:
    """rows: [{title, detail, thumbnail_url}]."""
    cleaned = []
    for r in rows:
        cleaned.append({
            "title": html.escape(r["title"]),
            "detail": html.escape(r["detail"]),
            "thumbnail_url": r.get("thumbnail_url"),
        })
    return {"card_type": "subscriptions", "rows": cleaned}


def _split_page_columns(page: list[ChapterLine], n: int = 3) -> list[list[dict]]:
    """Split one page into n columns preserving reading order and height balance.

    Each column gets a contiguous slice of the page (column 1 first, column 2
    next, ...) so columns read top-to-bottom in the same order as the plain
    text. A column that starts mid-version gets a ghost ``（续）`` band so the
    reader never loses which version the rows belong to.
    """
    if not page:
        return [[] for _ in range(n)]

    total = sum(line_weight(line) for line in page)
    target = math.ceil(total / n)
    cols: list[list[ChapterLine]] = []
    cur: list[ChapterLine] = []
    weight = 0.0
    for line in page:
        w = line_weight(line)
        # 达到或超过目标才切列（而不是"预测下一行会超就切"）：
        # 单行权重大时后者会产出单行孤列，让尾列堆积。
        # 版本头后必须至少跟一行，否则组头会被孤立在列尾。
        if (
            cur
            and weight >= target
            and len(cols) < n - 1
            and cur[-1].kind != "group"
        ):
            cols.append(cur)
            cur, weight = [], 0.0
        cur.append(line)
        weight += w
    if cur:
        cols.append(cur)
    while len(cols) < n:
        cols.append([])

    rendered: list[list[dict]] = []
    running = ""
    for col in cols:
        rows: list[dict] = []
        if col and col[0].kind not in ("group", "ghost") and running:
            rows.append({
                "main": html.escape(f"{running}（续）"),
                "meta": "",
                "group": True,
                "ghost": True,
            })
        for line in col:
            if line.kind in ("group", "ghost"):
                if line.kind == "group":
                    running = line.text.removesuffix("（续）")
                    main = f"▼ {line.text}"
                else:
                    main = f"▼ {line.text}（续）"
                rows.append({
                    "main": html.escape(main),
                    "meta": html.escape(line.meta),
                    "group": True,
                    "ghost": line.kind == "ghost",
                })
            else:
                rows.append({
                    "main": html.escape(line.text),
                    "meta": html.escape(line.meta),
                    "group": False,
                    "ghost": False,
                })
        rendered.append(rows)
    return rendered


def build_chapter_card(
    manga: dict,
    page: list[ChapterLine],
    page_no: int,
    page_count: int,
) -> dict:
    """Build one chapter-list card from one page of lines.

    ``manga`` must already carry ``cover_data_url`` (from ``embed_covers``).
    Only the first page shows the full manga header; later pages use the
    compact continuation header.
    """
    tags = []
    for t in manga.get("tags", []):
        if isinstance(t, str):
            tags.append({"text": html.escape(t), "class": "status-default"})
        else:
            tags.append({"text": html.escape(t["text"]), "class": t.get("class", "status-default")})

    card = {
        "card_type": "chapter",
        "cover_data_url": manga.get("cover_data_url"),
        "title": html.escape(manga["title"]),
        "chunks": _split_page_columns(page),
    }
    if page_no <= 1:
        card["is_continuation"] = False
        card["meta"] = html.escape(manga.get("meta", ""))
        card["tags"] = tags
        card["synopsis"] = html.escape(clean_description(manga.get("description")))
    else:
        card["is_continuation"] = True
        card["continuation"] = f"章节续 ({page_no}/{page_count})"
    return card


def resolve_cover_url(client: Any, thumbnail_url: str | None) -> tuple[str | None, dict | None]:
    """Resolve a Suwayomi thumbnail URL plus auth headers for cover download.

    Thin wrapper over ``utils.downloader.resolve_image_url`` (the single
    source of truth for same-origin auth policy, shared with download_cover).
    """
    from ..utils.downloader import resolve_image_url

    return resolve_image_url(client, thumbnail_url, client.auth_headers)


def _cover_data_url(path: str) -> str | None:
    """Downscale a local cover to a JPEG base64 data URL (or None on failure)."""
    try:
        from io import BytesIO

        from PIL import Image

        img = Image.open(path)
        img = img.convert("RGB")
        width = COVER_WIDTH
        height = max(1, round(img.height * width / img.width))
        img = img.resize((width, height), Image.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as exc:
        # 单张封面失败回退占位块即可，逐张 warning 会刷屏
        logger.debug(f"[{_PLUGIN_NAME}] 封面压缩失败（将显示占位块）: {path}: {exc}")
        return None


async def embed_covers(
    client: Any,
    items: list[dict],
    custom_tmp: str = "",
    retries: int = 3,
    concurrency: int = 6,
) -> list[dict]:
    """Download covers in parallel and attach ``cover_data_url`` to each item.

    Returns new dicts (originals untouched). ``cover_data_url`` is None when
    the cover is missing or failed — the template renders a placeholder.
    """
    from ..utils.downloader import download_images
    from ..utils.pusher import schedule_cleanup

    resolved = []
    for item in items:
        url, use_headers = resolve_cover_url(client, item.get("thumbnail_url"))
        resolved.append((item, url, use_headers))

    covers: dict[int, str | None] = {}
    grouped: dict[tuple, list[tuple[int, str]]] = {}
    for idx, (_item, url, use_headers) in enumerate(resolved):
        if url is None:
            covers[idx] = None
            continue
        key = tuple(sorted((use_headers or {}).items()))
        grouped.setdefault(key, []).append((idx, url))

    for key, entries in grouped.items():
        urls = [url for _, url in entries]
        if not urls:
            continue
        headers = dict(key) or None
        try:
            paths, tmp_dir = await download_images(
                urls, concurrency=concurrency, custom_tmp=custom_tmp,
                retries=retries, headers=headers,
            )
        except Exception as exc:
            logger.warning(f"[{_PLUGIN_NAME}] 封面批量下载失败: {exc}")
            for idx, _ in entries:
                covers[idx] = None
            continue
        for (idx, _), path in zip(entries, paths):
            if not path:
                covers[idx] = None
                continue
            # PIL 解码/缩放/编码是 CPU 密集操作，必须离开事件循环线程，
            # 否则压图期间整个机器人（所有会话）都会停止响应。
            covers[idx] = await asyncio.to_thread(_cover_data_url, path)
        if tmp_dir is not None:
            schedule_cleanup(tmp_dir, delay=60)

    result = []
    for idx, (item, _url, _headers) in enumerate(resolved):
        new_item = dict(item)
        new_item["cover_data_url"] = covers.get(idx)
        new_item.pop("thumbnail_url", None)
        result.append(new_item)
    return result


class CardCache:
    """In-memory TTL cache keyed by a stable hash of the tmpldata dict."""

    def __init__(self, ttl: float = 600.0, max_entries: int = 32):
        self._ttl = ttl
        self._max_entries = max_entries
        self._data: dict[str, tuple[float, str]] = {}

    def clear(self) -> None:
        """Drop every cached entry (e.g. after the renderer config changes)."""
        self._data.clear()

    @staticmethod
    def _key(tmpldata: dict) -> str:
        payload = json.dumps(tmpldata, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()

    def get(self, tmpldata: dict, now: float | None = None) -> str | None:
        key = self._key(tmpldata)
        entry = self._data.get(key)
        if entry is None:
            return None
        ts, path = entry
        t = now if now is not None else time.time()
        if t - ts > self._ttl:
            self._data.pop(key, None)
            return None
        return path

    def put(self, tmpldata: dict, path: str, now: float | None = None) -> None:
        key = self._key(tmpldata)
        t = now if now is not None else time.time()
        self._data[key] = (t, path)
        if len(self._data) > self._max_entries:
            oldest = min(self._data, key=lambda k: self._data[k][0])
            self._data.pop(oldest, None)


async def render_card(
    html_render: Any,
    tmpldata: dict,
    options: dict | None = None,
    timeout: float = 30.0,
) -> str | None:
    """Render tmpldata via the injected html_render; return local path or None."""
    opts = {
        "type": "jpeg",
        "quality": 95,
        "viewport_width": CARD_WIDTH,
        # 视口高度必须小于内容高度：服务端 scrollHeight = max(内容, 视口高)，
        # full_page 截图按 scrollHeight 输出，默认 720 会让矮卡片底部大片空白。
        "viewport_height": 100,
        # 880px 视口 × 1.8 设备像素比 → 约 1584px 物理像素输出，
        # 保证手机 2x/3x 屏上文字锐利（服务端默认 1.0x 会糊）
        "device_scale_factor_level": "ultra",
    }
    if options:
        opts.update(options)
    try:
        return await asyncio.wait_for(
            html_render(CARD_TEMPLATE, tmpldata, return_url=False, options=opts),
            timeout=timeout,
        )
    except Exception as exc:
        logger.warning(f"[{_PLUGIN_NAME}] 卡片渲染失败: {exc}")
        return None


async def render_card_cached(
    cache: CardCache,
    html_render: Any,
    tmpldata: dict,
    options: dict | None = None,
    timeout: float = 30.0,
) -> str | None:
    cached = cache.get(tmpldata)
    if cached:
        return cached
    path = await render_card(html_render, tmpldata, options=options, timeout=timeout)
    if path:
        cache.put(tmpldata, path)
    return path
