"""Grouped config schema helpers.

配置项按功能分组存储（与 WebUI 设置页、_conf_schema.json 的分组一致）：

- `server`: 服务器连接（server_url / auth_mode / username / password）
- `cards`: 卡片渲染（result_cards_enabled / card_render_timeout_sec / t2i_source / t2i_endpoint）
- `reading`: 阅读体验（max_pages / send_mode / image_fetch_mode）
- `pack`: 下载打包（download_format / download_concurrency / download_retries）
- `push`: 自动推送（auto_push_mode）
- `ai`: AI 漫画工具（enable_ai_tools / allow_ai_send / ai_max_sources / ...）
- `advanced`: 高级（check_interval / chapter_cache_hours / temp_dir 等）

所有读取统一走 `get_config_value()`，写入统一走 `set_config_value()`，
两者均兼容旧版平铺结构（旧键存在于顶层时按旧键读取/写入）。

旧版平铺配置迁移：`_conf_schema.json` 中保留了全部旧键（`invisible: true`，
对用户不可见），因此 AstrBot Core 的配置同步不会删除它们。插件每次加载
时调用 `migrate_legacy_config()`：非默认值的平铺键（升级残留或用户手改）
被同步进分组并清理，等于默认值的占位键（Core 补回的，不代表用户设置）
原样保留、永不覆盖分组——因此无需迁移标记，手改平铺键在任何加载后都
持续生效。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

# 旧键的"无意义值"（= _conf_schema.json 中 invisible 旧键的 default，
# 与旧版平铺 schema 的默认值一致）。Core 每次加载都会给缺失的 invisible
# 键补回这些默认值，它们不代表用户设置，迁移时原样保留、不得覆盖分组。
_LEGACY_KEY_DEFAULTS: dict[str, Any] = {
    "server_url": "http://localhost:4567",
    "auth_mode": "none",
    "username": "",
    "password": "",
    "result_cards_enabled": False,
    "card_render_timeout_sec": 30,
    "t2i_source": "system",
    "t2i_endpoint": "",
    "max_pages": 30,
    "send_mode": "image",
    "image_fetch_mode": "download",
    "download_format": "pdf",
    "download_concurrency": 6,
    "download_retries": 3,
    "auto_push_mode": "image",
    "enable_ai_tools": True,
    "allow_ai_send": True,
    "ai_max_sources": 5,
    "ai_results_per_source": 5,
    "ai_tool_timeout_sec": 60,
    "check_interval": 60,
    "chapter_cache_hours": 6,
    "chapter_list_show_cover": True,
    "default_source_id": 0,
    "search_result_ranking": True,
    "search_display_limit": 20,
    "search_refresh_truncated_titles": True,
    "search_alias_expansion": True,
    "search_source_priority": [],
    "search_source_langs": [],
    "search_source_blocklist": [],
    "search_max_sources": 5,
    "bangumi_mirror": False,
    "bangumi_mirror_url": "",
    "file_delivery_max_pages": 300,
    "temp_dir": "",
}

_INT_LEGACY_KEYS = {
    key
    for key, value in _LEGACY_KEY_DEFAULTS.items()
    if isinstance(value, int) and not isinstance(value, bool)
}

_BOOL_LEGACY_KEYS = {
    key for key, value in _LEGACY_KEY_DEFAULTS.items() if isinstance(value, bool)
}


def _normalize_legacy_value(key: str, value: Any) -> Any | None:
    """把手改配置文件产生的字符串旧值规范化为目标类型；无法规范化返回 None。"""
    if isinstance(_LEGACY_KEY_DEFAULTS.get(key), list):
        return config_str_list(value)
    if key in _INT_LEGACY_KEYS:
        if isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if key in _BOOL_LEGACY_KEYS:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    return value

CONFIG_GROUPS: dict[str, list[str]] = {
    "server": ["server_url", "auth_mode", "username", "password"],
    "cards": [
        "result_cards_enabled",
        "card_render_timeout_sec",
        "t2i_source",
        "t2i_endpoint",
    ],
    "reading": ["max_pages", "send_mode", "image_fetch_mode"],
    "pack": [
        "download_format",
        "download_concurrency",
        "download_retries",
        "file_delivery_max_pages",
    ],
    "push": ["auto_push_mode"],
    "ai": [
        "enable_ai_tools",
        "allow_ai_send",
        "ai_max_sources",
        "ai_results_per_source",
        "ai_tool_timeout_sec",
    ],
    "search_sources": [
        "search_source_priority",
        "search_source_langs",
        "search_source_blocklist",
        "search_max_sources",
    ],
    "advanced": [
        "check_interval",
        "chapter_cache_hours",
        "chapter_list_show_cover",
        "default_source_id",
        "search_result_ranking",
        "search_display_limit",
        "search_refresh_truncated_titles",
        "search_alias_expansion",
        "bangumi_mirror",
        "bangumi_mirror_url",
        "temp_dir",
    ],
}

KEY_TO_GROUP: dict[str, str] = {
    key: group for group, keys in CONFIG_GROUPS.items() for key in keys
}


def get_config_value(config: dict, key: str, default: Any = None) -> Any:
    """读取配置项，优先读分组，回退到旧版平铺键。"""
    group = KEY_TO_GROUP.get(key)
    if group is not None:
        section = config.get(group)
        if isinstance(section, dict) and key in section:
            return section[key]
    return config.get(key, default)


def config_bool(value: Any, default: bool = False) -> bool:
    """布尔配置读取：容忍手改配置文件里的字符串写法（"false"/"0"/"开启"）。

    命令路径与 AI 路径共用，避免同一开关在两条路径解析结果不同。
    """
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "开启"}
    return bool(value)


def config_str_list(value: Any, *, max_items: int = 20) -> list[str]:
    """Read a string-list config value tolerantly.

    Accepts a real list (WebUI) or a comma/newline-separated string (核心表单
    或手改配置文件). Items are NFKC-normalized, whitespace-collapsed and
    case-insensitively deduplicated; non-string input yields an empty list.
    """
    if isinstance(value, str):
        raw_items = re.split(r"[\r\n,，]+", value)
    elif isinstance(value, (list, tuple)):
        raw_items = [item for item in value if isinstance(item, str)]
    else:
        return []

    items: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        item = unicodedata.normalize("NFKC", raw)
        item = re.sub(r"\s+", " ", item).strip()
        if not item:
            continue
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
        if len(items) >= max_items:
            break
    return items


def set_config_value(config: dict, key: str, value: Any) -> None:
    """写入配置项到所属分组。

    顶层旧平铺键仅在值为**非默认**（手改残留/升级残留）时清理；默认占位
    键保留原样，避免 Core 每次加载重新补键并打 "Config key missing" 日志。
    """
    group = KEY_TO_GROUP.get(key)
    if group is None:
        return
    section = config.get(group)
    if not isinstance(section, dict):
        section = {}
        config[group] = section
    section[key] = value
    if config.get(key) != _LEGACY_KEY_DEFAULTS.get(key):
        config.pop(key, None)


def flatten_config(config: dict, keys: list[str]) -> dict:
    """将分组配置展开为仅含指定键的平铺 dict（旧版平铺键同样收集）。"""
    flat: dict = {}
    for key in keys:
        group = KEY_TO_GROUP.get(key)
        if group is not None:
            section = config.get(group)
            if isinstance(section, dict) and key in section:
                flat[key] = section[key]
                continue
        if key in config:
            flat[key] = config[key]
    return flat


def migrate_legacy_config(config: dict) -> bool:
    """把旧版平铺配置项同步到分组结构，返回是否发生了变更（需保存）。

    `_conf_schema.json` 中保留的全部旧键（`invisible: true`）使 AstrBot
    Core 的配置同步不会删除它们。本函数在插件 `__init__` 中**每次加载**
    执行（无需迁移标记）：

    - 旧键值**等于默认值**（`_LEGACY_KEY_DEFAULTS`）：Core 补回的无意义
      占位（用户从未设置过），原样保留——不迁移、不覆盖分组，也不删除
      （删除会导致 Core 每次加载重新补键并打日志）。
    - 旧键值**非默认**：只可能是升级残留或用户手改配置文件，同步进分组
      （优先于分组内刚被 Schema 补的默认值）并清理旧键——因此手改平铺键
      在任何一次加载后都持续生效，且清理后不会在后续覆盖 WebUI 修改。
    """
    changed = False
    for key in list(config):
        if key not in KEY_TO_GROUP:
            continue
        value = _normalize_legacy_value(key, config[key])
        if value is None:
            continue
        if value == _LEGACY_KEY_DEFAULTS.get(key):
            continue
        set_config_value(config, key, value)
        changed = True
    return changed
