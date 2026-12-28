# 开发指南

本文档面向插件开发者，介绍项目架构、开发环境搭建、测试方法和代码规范。

## 项目结构

```
astrbot_suwayomi_server/
├── main.py                    # 插件入口，薄调度层——所有业务逻辑委托给子模块
├── metadata.yaml              # AstrBot 插件元数据
├── _conf_schema.json          # AstrBot 配置 schema（WebUI 自动生成配置表单）
├── requirements.txt           # Python 运行时依赖
├── pyproject.toml             # uv 开发项目文件（依赖 + dev 组）
├── suwayomi/
│   ├── __init__.py            # PLUGIN_NAME 常量
│   ├── client.py              # Suwayomi GraphQL 异步 HTTP 客户端
│   ├── config.py              # 分组配置读写、旧版平铺配置迁移（get/set/flatten/migrate）
│   ├── models.py              # 数据模型定义
│   ├── service.py             # 业务逻辑层（漫画/章节解析、搜索选源、缓存策略、格式化）
│   ├── chapter_view.py        # 章节列表展示模型（scanlator 分组、版本组头、按版本分页、文本行）
│   ├── description.py         # 简介提取纯函数（剥离 tachiyomix 1.7 回退元数据，CJK/emoji 保留）
│   ├── ranking.py             # 搜索相关度打分器（归一化 + 五级证据，纯函数零依赖）
│   ├── bangumi.py             # Bangumi 别名解析（简称→官方名、镜像回退链、探针构建）
│   ├── cards.py               # 指令结果卡片（T2I 模板、数据准备、简介清洗、封面嵌入、渲染缓存）
│   ├── t2i.py                 # 独立 T2I 端点客户端（t2i_source=custom 时使用）
│   ├── ai_service.py          # Agent 结构化搜索、章节查询与订阅管理（无发送副作用）
│   ├── ai_tools.py            # AstrBot FunctionTool Schema 与注册工厂
│   └── updater.py             # 更新引擎（check_updates + run_update_loop）
├── utils/
│   ├── __init__.py
│   ├── downloader.py          # 图片下载管道（download_one/download_images/download_cover/fetch_pages_local）
│   ├── pack.py                # 图片打包工具（ZIP/CBZ/PDF；pack_images 产物 chmod 0644 供跨 uid 发送）
│   ├── pusher.py              # 推送投递（push_chapter_images/push_chapter_file）+ schedule_cleanup/schedule_cleanup_file
│   └── subscription.py        # 订阅管理器（AstrBot KV 存储封装）
├── web/
│   ├── __init__.py
│   └── api.py                 # WebUI API handler 函数（依赖注入，独立可测试）
├── pages/
│   └── dashboard/
│       ├── index.html         # 管理面板页面（3 Tab: 仪表盘/订阅管理/设置）
│       ├── app.js             # 前端逻辑（Tab 切换、API 调用、DOM 渲染）
│       └── style.css          # 样式（支持 light/dark 主题）
├── tests/
│   ├── __init__.py
│   ├── conftest.py             # Mock astrbot 模块（独立运行集成测试）
│   ├── test_pack.py           # 打包功能单元测试
│   ├── test_models.py         # 数据模型单元测试
│   ├── test_client.py         # 客户端单元测试（mocked HTTP）
│   ├── test_downloader.py     # 图片下载/封面下载/共享临时目录权限单元测试
│   ├── test_subscription.py   # 订阅管理单元测试
│   ├── test_ranking.py        # 搜索相关度打分器单元测试
│   ├── test_bangumi.py        # Bangumi 别名解析单元测试
│   ├── test_search_ranking.py # 搜索排序/截断刷新/扩展命令级测试
│   ├── test_web_api.py        # WebUI API handler 单元测试
│   ├── test_batch_subscribe.py # 批量订阅参数解析单元测试
│   ├── test_push.py           # 自动推送单元测试
│   ├── test_updater.py        # 更新引擎单元测试
│   ├── test_ai_service.py     # Agent Tool 服务层单元测试
│   ├── test_ai_tools.py       # AstrBot Tool call() 调度回归测试
│   ├── test_help.py           # 帮助与工具描述中的章节选择写法回归测试
│   ├── test_list_chapters.py  # /漫画 章节 分组、卡片上限/文本回退与封面逻辑
│   ├── test_chapter_view.py   # 分组/行构建/版本分页/文本切分单元测试
│   ├── test_config.py         # 分组配置读写与旧版配置迁移单元测试
│   ├── test_config_reset.py   # 配置回退/重置单元测试
│   ├── test_service.py        # service 业务函数单元测试
│   ├── test_resolve_manga.py  # 漫画引用解析（ID:/搜索编号/名称）与三类报错
│   ├── test_search_index_lookup.py # 会话搜索编号缓存读取（TTL/会话隔离）
│   ├── test_unsubscribe.py    # /漫画 取消订阅 的 ID: 引用与订阅校验
│   ├── test_subscribe_command.py # /漫画 订阅 的编号/ID: 引用形式
│   ├── test_command_wiring.py # 阅读/下载 调用点透传 index_lookup 的回归守卫
│   ├── helpers.py             # 测试助手（事件/章节构造等）
│   ├── test_cards.py          # 卡片模块单元测试（数据准备/封面嵌入/渲染/缓存）
│   ├── test_description.py    # 简介提取单元测试（tachiyomix 1.7 回退元数据剥离/干净简介不变）
│   ├── test_card_commands.py  # 命令卡片路径回归测试
│   ├── test_live_skip.py      # live 探活助手单元测试
│   ├── test_t2i.py            # 独立 T2I 端点客户端单元测试（URL 归一化/请求/落盘）
│   ├── test_live_api.py       # 客户端/搜索排序/Bangumi 别名的集成测试
│   ├── test_live_t2i.py       # 独立 T2I 端点集成测试（不可达时自动跳过）
│   └── test_live_web_api.py   # WebUI API handler 集成测试
├── docs/
│   ├── dev/                   # 开发者文档（本目录）
│   └── superpowers/           # 设计文档和实现计划
├── CHANGELOG.md
├── LICENSE
└── README.md                  # 用户文档
```

## 架构概览

```
┌─────────────────────────────────────────────────┐
│                  AstrBot Core                    │
│  (Event Bus, Plugin Manager, KV Storage, Chat)  │
└──────────────────┬──────────────────────────────┘
                   │ @filter.command / on_astrbot_loaded
┌──────────────────▼──────────────────────────────┐
│              main.py — SuwayomiPlugin            │
│  ┌────────────┐ ┌────────────┐ ┌──────────────┐ │
│  │ Commands   │ │ Update     │ │ Search Cache │ │
│  │ (薄调度层)  │ │ Loop (后台)│ │ (TTL 10min)  │ │
│  └──────┬─────┘ └─────┬──────┘ └──────┬───────┘ │
│         │             │               │          │
│  ┌──────▼─────────────▼───────────────▼───────┐  │
│  │          suwayomi/service.py               │  │
│  │  resolve_manga / resolve_chapter /         │  │
│  │  get_or_fetch_chapters / fmt helpers       │  │
│  └──────┬─────────────┬───────────────────────┘  │
│         │             │                          │
│  ┌──────▼─────────────▼───────┐                  │
│  │    suwayomi/client.py     │                  │
│  │ SuwayomiClient (GraphQL)  │                  │
│  └──────────┬────────────────┘                  │
│             │                                   │
│  ┌──────────▼────────────────┐                  │
│  │    suwayomi/models.py     │                  │
│  │ Source, Manga, Chapter    │                  │
│  └───────────────────────────┘                  │
│                                                  │
│  ┌───────────┐  ┌────────────┐  ┌────────────┐  │
│  │ utils/    │  │ utils/     │  │ utils/      │  │
│  │download.py│  │ pusher.py  │  │ pack.py     │  │
│  └───────────┘  └────────────┘  └────────────┘  │
│                                                  │
│  ┌───────────────────────────────────────────┐   │
│  │         utils/subscription.py             │   │
│  │  SubscriptionManager (KV Storage)         │   │
│  └───────────────────────────────────────────┘   │
└──────────────────────────────────────────────────┘
                   │ GraphQL over HTTP
┌──────────────────▼──────────────────────────────┐
│           Suwayomi-Server (:4567)                │
│  /api/graphql  (GraphQL Endpoint)                │
│  /api/v1/...   (REST Legacy)                     │
└─────────────────────────────────────────────────┘
```

### 核心模块

#### `main.py` — 插件主类（薄调度层）

- 继承 `astrbot.api.star.Star`
- 使用 `@filter.command_group("漫画")` 组织命令
- `__init__` 中初始化客户端、订阅管理器、搜索缓存，注册 7 个 WebUI API 端点，并尝试启动后台循环（热重载时事件循环已运行则立即启动）
- `@filter.on_astrbot_loaded()` 中构建更新检查闭包并启动后台任务（作为首次启动的兜底）
- `terminate()` 中取消后台任务、取消未执行的临时目录清理任务（`cancel_pending_cleanups`），并关闭 HTTP 会话
- WebUI 保存配置时 (`rebuild_client`) 取消旧后台任务、按新间隔重启循环，并清除搜索缓存
- 搜索缓存使用 `(timestamp, {index: Manga})` 结构，10 分钟 TTL 自动过期，并按会话数上限（64）淘汰最旧条目（`ttl_cache_store` / `ttl_cache_lookup`）
- 所有业务逻辑委托给 `suwayomi/service.py`、`suwayomi/updater.py`、`utils/downloader.py`、`utils/pusher.py`

#### `suwayomi/config.py` — 分组配置与旧版配置迁移

- 配置项按功能分组存储（`server` / `cards` / `reading` / `pack` / `push` / `ai` / `advanced` 七组），与 `_conf_schema.json`、WebUI 设置页一致
- `get_config_value(config, key, default)` — 读取（分组优先，回退旧版平铺键）；`set_config_value(config, key, value)` — 写入分组（旧平铺键仅在值为非默认时清理，默认占位键保留避免 Core 补键日志）；`flatten_config(config, keys)` — WebUI API 平铺展开
- `migrate_legacy_config(config)` — 插件每次加载在 `__init__` 中调用，无状态幂等：非默认值的平铺键（升级残留或手改）同步进分组并清理，等于 `_LEGACY_KEY_DEFAULTS` 的占位键（Core 补回的无意义默认值）原样保留、永不覆盖分组；无变更时不触发保存
- `_conf_schema.json` 保留全部旧键为 `invisible: true`，使 AstrBot Core 的配置同步不会删除用户旧值；`test_legacy_defaults_match_schema` 双向校验 schema 与代码定义一致

#### `suwayomi/ranking.py` — 搜索结果相关度打分器

纯函数模块：归一化（NFKC/大小写/繁简/日文字形/标点）+ 五级证据打分（相等/包含/反向包含/子序列/部分重叠）+ 稳定排序。命令、AI 工具与批量订阅三条路径共用。

#### `suwayomi/bangumi.py` — Bangumi 别名解析与镜像回退

bgm.tv 模糊搜索解析官方译名/别名（top-5 条目 + 日文字形变体重试），构建探针供搜索命令无强命中时重搜；`bangumi_mirror` 开启时改用镜像（填写了自定义地址则仅用自定义，留空用内置公共镜像）。

#### `suwayomi/service.py` — 业务逻辑层

- 独立 async 函数，依赖注入参数（`client`、`sub_mgr`、`get_kv_data` 等）
- `resolve_manga(client, sub_mgr, umo, name_or_id, cmd, *, index_lookup=None)` — 漫画引用解析：`parse_manga_ref` 把输入分成 `ID:数字` / 裸数字（搜索结果编号）/ 名称三类（详见「检索机制」）
- `resolve_chapter(chapters, chapter_num, manga_name_or_id, cmd)` — 命令层章节选择，委托 `match_chapters`（返回候选 + 匹配结果）；支持编号 `5`、`38.5`、`第5话`、`第01卷`、章节名（精确/唯一包含）与 `ID:123`。名称归一化用 `chapter_name_key`（NFKC → 繁简 → casefold → 去装饰标点 → 剥整数部分前导零，保留 `.`/`-`）。编号命中多个时列候选让用户选；跨单位（如 `第3卷` 只有 `第03话`）或源站编号与名称不一致时也列出候选，不直接命中。AI 工具的 `selector` 不走这套解析，只接受 `latest`/`list`/章节号/`ID:数字`
- `parse_chapter_number_text(text)` — 编号解析（`5`、`第5话`、`第38.5話`、`第01卷`）
- 源选择：`select_search_sources` / `select_search_sources_for_config`（置顶 → 语言偏好 → 扩展多样性 → 变体补位；默认配置等价旧行为）、`visible_sources_for_config` / `searchable_sources_for_config`（屏蔽过滤，后者排除 Local 并诊断全屏蔽）、`resolve_source_ref`（显示名/`ID:` 严格解析）、`match_source_hint`（命令侧源提示：归一化后前缀/语言代码匹配）、`split_search_query`（从完整消息解析关键词与尾部源提示，多词标题用 `+` 连接）。屏蔽列表只对完整源目录解析一次；搜索 await 期间配置变更会在落缓存/返回前复验结果。
- `get_or_fetch_chapters(client, get_kv_data, put_kv_data, config, manga_id, force)` — 智能缓存/拉取章节
- `search_best_match(client, config, name, source_filter)` — 跨源搜索最佳匹配
- 格式化工具：`fmt_chapter_num`、`fmt_chapter_label`、`fmt_delivery_failure_message`（按失败原因区分提示文案）、`normalize_zh`
- 缓存管理：`get_chapter_timestamp` / `set_chapter_timestamp`（模块级 `asyncio.Lock` 串行化读-改-写，防并发覆盖）；通用 TTL 缓存助手 `ttl_cache_store` / `ttl_cache_lookup`
- 常量：`STATUS_EMOJI`、`KV_CHAPTER_TS`

#### `suwayomi/chapter_view.py` — 章节列表展示模型

- 纯数据（无网络、无渲染），文本列表与 T2I 卡片共用同一套分组与分页结果
- `group_chapters(chapters)` — 按清洗后的完整 `scanlator` 分桶（空值归「未标注」，显示名截到 20 字）；时间戳统一归一化为毫秒；版本按 `latest_upload` 降序（同值按最大 `source_order`、组名），组内按 `source_order` 升序
- `build_lines(groups)` — 生成 `ChapterLine(kind, text, meta, chapter_id, group)`：`group` 为版本头（`N 话 · 更新 MM-DD`，跨年 `YYYY-MM-DD`），`line` 为 `#N 名称`；章节行始终带 `#N`，`(ID:x)` 仅在同组内文本完全重复时追加；单版本不产生版本头
- `paginate(lines)` — 按版本边界装箱（每页权重预算 `CHAPTER_PAGE_WEIGHT=130`，列首续标题在渲染时另计、至多 +2）；整组放不下但不超过一页时另起一页，超一页的版本组内均衡切分并在续页重复 `（续）` 版本头；无版本头的单版本列表按权重直接切页
- `chunk_page(page, limit=1500)` / `fmt_text_line(line)` — 文本消息切分（续消息重复版本头、消息不以版本头结尾）与单行格式化
- `fmt_upload_date(ts)` — 兼容毫秒/秒时间戳，0/非法值返回空串；本地时区，同年 `%m-%d`、跨年 `%Y-%m-%d`

#### `suwayomi/description.py` — 简介提取

纯函数 `extract_synopsis(text)`：剥离 keiyoushi 扩展在旧版宿主（Extension API 1.6 / Suwayomi）上通过 `MarkdownDescription` 写回 description 的评分/统计头、`**Label:**` 额外信息、`**Alternative Names:**`、`**Links:**` 段；仅匹配已知生成格式，干净简介原样返回且幂等。卡片渲染与 AI 摘要共用，原始 `Manga.description` 不被修改。

#### `suwayomi/ai_service.py` / `suwayomi/ai_tools.py` — Agent Tool 层

- `ai_tools.py` 使用显式 JSON Schema 定义并注册六个 Tool：`suwayomi_search_manga`、`suwayomi_get_chapters`、`suwayomi_send_chapter`、`suwayomi_subscribe_manga`、`suwayomi_get_subscriptions`、`suwayomi_unsubscribe_manga`
- Tool 子类覆写 `call()` 并从 Agent `ContextWrapper` 取得当前事件，不依赖 `star_manager` 只执行一次的 handler partial 绑定，因此保存配置后重新注册仍可正常调用
- `ai_service.py` 负责跨源并行搜索、漫画元数据序列化、章节选择和重复章节候选返回、订阅/取消订阅/订阅列表查询，不发送消息
- 搜索与章节 Tool 返回稳定 `manga_id` / `chapter_id`，不依赖命令模式的数字编号缓存
- 阅读发送候选按 `(unified_msg_origin, sender_id)` 隔离 10 分钟，同一时间仅允许一个发送任务（`asyncio.Lock` 防止并发）
- AstrBot 成功执行 `/reset` 后，`after_message_sent` 钩子按 `unified_msg_origin` 清除搜索缓存、AI 章节候选和发送锁；权限拒绝或重置失败不清理
- `suwayomi_send_chapter` 只有在 `allow_ai_send=true`、用户意图已确认且章节来自当前发送者最近查询结果时才发送；默认打包 PDF，用户可明确指定 ZIP、CBZ 或图片
- 订阅 Tool 均含 `confirmed_user_intent` 守卫，防止 Agent 未确认即执行有副作用的 KV 写入；`suwayomi_subscribe_manga` 支持可选 `push_enabled` 参数同时开启自动推送，已订阅时仍可补充开启推送

#### `suwayomi/updater.py` — 更新引擎

- `check_updates(client, sub_mgr, context, config, get_kv_data, put_kv_data, update_lock, push_chapter_images_fn, push_chapter_file_fn, force, render_update_card_fn)` — 全部订阅检查，同步标题，检测新章节，推送通知，自动推送内容。`update_library()` 调用有 30 秒超时，避免挂死。逐订阅检查通过 `asyncio.Semaphore(_UPDATE_CONCURRENCY=5)` 并行执行（`_check_one_manga`），单条损坏/失败不中断整轮；完成时写入 `suwayomi_last_update_check` 时间戳。`_check_one_manga` 返回 6 元组（含 `manga_obj`，供更新卡片使用封面/状态/简介）；`render_update_card_fn` 注入后，推送通知优先渲染为多部更新卡片，失败回退文本
- `run_update_loop(interval, check_fn)` — 后台循环包装器，被 `main.py` 的 `_start_bg_task` 启动。正确处理 `CancelledError`，Task 异常退出时有日志记录。
- 所有依赖通过参数注入，`push_chapter_images_fn` 和 `push_chapter_file_fn` 在 `main.py` 的 `_build_check_updates_fn` 中预绑定

#### `suwayomi/cards.py` — 指令结果卡片（T2I 渲染）

- `CARD_TEMPLATE` — 单个 Jinja2 HTML 模板字符串，含 7 种卡片变体（搜索/订阅确认/批量订阅/我的订阅/更新/章节头部/章节续卡），远程 T2I 服务端原生渲染
- `build_*` 数据准备纯函数 — 生成 `tmpldata`，标题/章节名等用户可控文本统一 `html.escape()`；漫画简介先经 `description.extract_synopsis` 剥离扩展回退元数据，再由 `clean_description` 清洗（去 HTML 标签/实体、折叠空白、截断）后转义，章节列表、订阅确认、更新通知卡片均展示；`build_chapter_card(manga, page, page_no, page_count)` 把 `chapter_view` 的一页 `ChapterLine` 渲染成一张卡（三列；版本头 `▼ 名称` + `N 话 · 更新 日期`；跨列时插入灰色 `名称（续）` 虚线条；第一页带完整表头，续页用 `章节续 (i/n)` 迷你头部）
- `embed_covers(client, items)` — 复用 `utils/downloader.download_images` 并发下载封面（带认证头，同源策略与 `download_cover` 一致），PIL 压缩为 320px 宽 JPEG 后以 base64 data URL 嵌入；失败置 `cover_data_url=None`（模板渲染占位块）
- `render_card(html_render, tmpldata, timeout)` — `asyncio.wait_for` 包裹 `html_render(return_url=False)`，880px 宽 JPEG q95、1.8x 设备像素比（约 1584px 物理宽）；任何异常/超时返回 `None`（调用方回退纯文本）
- `CardCache` — 以 `sha1(tmpldata)` 为键的 TTL 内存缓存（默认 600s），避免相同查询重复渲染；缓存文件由 `schedule_cleanup_file` 延后清理
- 命令接入统一套路：开关开 → `embed_covers` → `render_card_cached`（成功 `yield` 图片 / 失败回退原文本）；章节列表按页循环渲染，某页失败后该页及后续页改走文本
- 渲染器由 `main.py` 的 `_card_render_fn()` 注入：`t2i_source=system` 用 `Star.html_render`（AstrBot 全局 T2I 配置），`t2i_source=custom` 用 `suwayomi/t2i.py` 的独立端点渲染器；渲染失败进入 5 分钟冷却（`_card_cooldown_until`）

#### `suwayomi/t2i.py` — 独立 T2I 端点客户端

- `normalize_endpoint(endpoint)` — 归一化服务地址：去尾斜杠、剥掉误粘贴的 `/generate`、缺 `/text2img` 时补全（与 AstrBot 核心 URL 规则一致）
- `render_custom_template(endpoint, tmpl, tmpldata, options, timeout)` — POST `{base}/generate`，载荷 `{tmpl, tmpldata, options, json: false}`；响应字节按 Content-Type 写入 `.jpg`/`.png` 临时文件并返回路径；非 200 / 空响应抛 `RuntimeError`，空端点抛 `ValueError`
- `make_endpoint_renderer(endpoint)` — 返回与 `Star.html_render` 同签名的可调用对象（`tmpl, data, return_url=False, options=None`），通过 `_card_render_fn()` 注入 `render_card_cached`；`return_url=True` 不支持（本插件恒用本地文件）
- 不使用 AstrBot 的 `download_image_by_url`：核心路径会注入 Shiki runtime 与 `t2i_active_template` 逻辑，独立端点只需原样渲染插件模板
- 端点留空时 `main._card_render_fn()` 打印一次性警告并回退系统渲染器（`_t2i_endpoint_warned` 去重，WebUI 保存配置后重置）

#### `utils/downloader.py` — 图片下载管道

- `download_one(session, url, dest, retries, headers)` — 单图下载，指数退避重试；流式读取并对单响应设 64MB 字节上限（防恶意源超大响应打满内存/磁盘）；禁用自动重定向并逐跳校验目标（同 origin 或公网放行，跳向第三方私网拒绝，上限 4 跳），跨源跳转丢弃 `headers` 并对连接后的实际对端 IP 复检，防 302 绕过 `resolve_image_url` 的私网过滤与凭据泄露
- `download_images(urls, concurrency, custom_tmp, retries, headers)` — 并行批量下载，返回 `(paths, tmp_dir)`。`headers` 参数用于注入认证头（`client.auth_headers`），逐请求传递（不设 session 级），确保认证服务器下的图片下载正常且跨源重定向不泄露凭据。配置 `custom_tmp`（共享临时目录）时：`_prepare_shared_tmp_root` 只放宽本次新建的各级目录，`download_images` 再用 `O_NOFOLLOW` 打开 `mkdtemp` 子目录并 `fchmod 0o711`（可穿越、不可列目录），供不同 uid 的 OneBot 端访问；若失败或上级目录缺少 `o+x`，按路径输出一次性 `warning` 指出阻塞点。默认临时目录保持 `0o700`。打包产物由 `pack_images()` 统一补为 `0o644`，避免发送端在严格 umask 下读取失败。`O_NOFOLLOW` 仅保护权限放宽步骤，`temp_dir` 仍不应指向其他 uid 可写的目录
- `download_cover(client, thumbnail_url, custom_tmp, retries, headers)` — 下载单张漫画封面到临时目录，返回 `(local_path, tmp_dir)`；失败返回 `(None, None)`，供 `/漫画 章节` 列表顶部展示封面
- `fetch_pages_local(client, chapter_id, max_pages, concurrency, custom_tmp, retries, headers)` — 获取页面列表并下载到临时目录，返回 `(total_pages, page_urls, local_paths, tmp_dir)`。透传 `headers` 到 `download_images`；文件打包路径（下载/AI 发送/file 推送）统一传 `max_pages=get_file_delivery_max_pages(config)`（配置 `file_delivery_max_pages`，默认 300）
- `resolve_image_url(client, thumbnail_url, auth_headers)` — 封面 URL 决策：相对路径拼服务器地址并带认证头；绝对 URL 仅同源时附凭据；第三方绝对地址指向私网/环回（字面 IP，含十进制/八进制/十六进制写法，以及 localhost 与尾点写法）时拒绝（防 SSRF），调用方按无封面降级

#### `utils/pusher.py` — 推送投递

- `push_chapter_images(client, context, config, umo, title, chapter, fetch_pages_local_fn)` — 推送章节为图片（支持 `send_mode=forward` 合并转发）
- `push_chapter_file(context, config, umo, title, chapter, fetch_pages_local_fn)` — 推送章节为打包文件（ZIP/CBZ/PDF），页数上限由 `file_delivery_max_pages` 控制（默认 300，可调）
- 进入消息链的标题/章节名统一经 `service.sanitize_for_message` 清洗（源站可控文本，防伪造系统提示行）
- `build_image_chain(...)` — 阅读、自动推送、AI 发送共用的图片/合并转发消息链构建器
- `schedule_cleanup(tmp_dir, delay)` — 延迟清理临时目录；任务登记到 `_cleanup_tasks`，插件卸载时由 `cancel_pending_cleanups()` 统一取消
- `is_aiocqhttp_target(context, umo)` — 检测平台是否为 aiocqhttp（用于 forward 模式判断）

#### `suwayomi/client.py` — GraphQL 客户端

- 基于 `aiohttp.ClientSession` 的异步 HTTP 客户端
- 所有 Suwayomi 交互通过 `POST /api/graphql` 发送 GraphQL 查询/变更
- 支持三种认证模式：无认证、Basic、JWT（自动刷新）
- `get_sources()` 结果缓存 60 秒（`_sources_cache`），减少命令与更新循环中的重复请求
- 提供 `auth_headers` 属性，暴露认证头供图片下载时复用（Basic 返回 `Basic ...`，JWT 返回缓存的 `Bearer ...` token）
- `_post_graphql()` — 底层 HTTP POST，处理 JSON 解析、错误归一化、网络异常捕获
- `_raw_query()` — 上层认证查询，调用 `_ensure_jwt()`，通过 `_response_data()` 统一校验响应
- JWT 认证使用 `asyncio.Lock` 保护，`_is_unauthorized()` 检测 HTTP 401 / GraphQL Unauthorized 两种失效，`_renew_jwt()` 自动执行 refresh → re-login 降级续期

#### `suwayomi/models.py` — 数据模型

- 纯数据类（`@dataclass`），无副作用
- `from_dict()` 工厂方法处理 API 返回的 JSON，强制类型转换（API 返回字符串数字）
- `Source.id` 为 `str` 类型（Suwayomi 的 `LongString` 标量）

#### `utils/subscription.py` — 订阅管理

- 通过 AstrBot 的 `get_kv_data()` / `put_kv_data()` 持久化
- 数据结构：`{manga_id: {title, source_id, latest_chapter_id, subscribers: {umo: {push_enabled: bool}}}}`
- `umo`（`unified_msg_origin`）是 AstrBot 的会话唯一标识
- 所有写操作（订阅/取消/推送开关/章节进度/标题同步/偏好）由内部 `asyncio.Lock` 串行化读-改-写，防止后台更新循环与用户操作并发时互相覆盖
- `delete_manga(manga_id)` — 删除漫画的全部订阅者（公开方法）

#### `web/api.py` — WebUI API handlers

- 独立 async 函数，通过参数注入依赖（`client`、`sub_mgr`、`config`），便于单元测试
- 8 个 handler：`api_status`、`api_subscriptions`、`api_subscription_delete`、`api_subscription_push`、`api_config_get`、`api_config_post`、`api_sources`、`api_update`
- 成功返回 `dict`（HTTP 200），错误返回 `(dict, int)` 元组（HTTP 4xx/5xx）
- `main.py` 中通过 `_json_response()` 辅助方法统一处理返回格式

#### `pages/dashboard/` — 管理面板前端

- AstrBot Plugin Pages，通过 Bridge SDK 的 `postMessage` 机制与后端通信
- 单页面 3 Tab 结构：仪表盘（状态卡片 + 订阅总览 + 更新检查）、订阅管理（五维筛选 + 删除单条订阅）、设置（配置表单）
- 订阅表按（漫画 + UMO）展开为独立行，每行可单独删除
- 原生 HTML/CSS/JS，零外部依赖
- 支持 light/dark 主题（CSS 变量，由 AstrBot 自动设置 `data-theme` 属性）
- 事件委托模式处理按钮点击，避免 XSS 风险
- 使用自定义 DOM 弹窗（`showConfirm()`）替代原生 `confirm()`，兼容 sandbox iframe（无 `allow-modals`）

### 数据流

#### 检索机制（三条入口）

命令、AI 工具、批量订阅三条检索入口共用 `suwayomi/ranking.py` 的归一化与相关度打分；**Bangumi 别名扩展与截断标题刷新仅命令路径启用**。

```
/漫画 搜索 ──┐
AI 工具调用 ──┼──► 选源 ──► 并发搜索各源 ──► 相关度排序 ──► 展示 / 结构化返回
批量订阅   ──┘        （命令路径额外：Bangumi 别名扩展 + 截断标题刷新）
```

**打分档位**（`ranking.score_title`；同分保持原顺序，打分失误最多退化为现状）：

| 档位 | 条件 | 分数 |
|------|------|------|
| 完全相等 | 归一化后一字不差 | 1000 |
| 正向包含 | 关键词是标题子串 | 900 − 多余长度×2 − 位置惩罚 |
| 多词项 | 按空格/`+` 分词后全部命中标题 | 895 − 多余长度×2 |
| 反向包含 | 标题是关键词子串且覆盖 ≥60%（标题 ≥3 字） | 880 − 缺失长度×3 |
| 子序列（简称） | 关键词各字符按序命中、允许间隔（fzf 式紧凑度） | 800–860 |
| 部分重叠 | 字符覆盖率 + 序列相似度 + 词项命中率 | ≤800 |

**命令路径（`/漫画 搜索`，`main.search_manga`）：**

```
用户输入
   │
   ▼
① 解析参数 & 选源
   · split_search_query 从整条消息拆出「关键词 + 源名提示」（提示不匹配则并回关键词）
   · visible_sources_for_config 先移除被屏蔽源（用户侧等同不存在）
   · 指定源名 → 单源；未指定 → select_search_sources_for_config
     顺序：置顶源 → 语言偏好 → 扩展去重补足，取 search_max_sources（默认 5）
     默认配置下等价于旧逻辑：跳过 Local，优先不同扩展，语言变体排后
   │
   ├───────────────────────────────┐
   ▼                               ▼
② Bangumi 别名解析（并行）        ③ 并发搜索全部源
   resolve_aliases（链级 20s）      每源 15s 超时，单源失败不阻塞
   top-5 条目 + 日文字形变体重试
   │                               │
   └───────────────┬───────────────┘
                   ▼
④ 截断标题刷新（≤5 条，单条 10s）：以 .../… 结尾 → fetchManga 详情页补全
   失败保留原标题（排序有反向包含兜底）
                   │
                   ▼
⑤ 相关度排序；解析可信时叠加 alias_boost（官方别名子串关联 / 探针溯源，防别名投毒）
                   │
                   ▼
⑥ 无强命中（<800）且能生成探针：≤3 个探针 × target_sources 二轮重搜（每探针每源 15s）
   新结果并入重排；仍未达 800 则整批丢弃，只提示候选全名
                   │
                   ▼
⑦ 展示：排序开 → 前 search_display_limit 条（默认 20）混排 + 编号缓存（600s）
        排序关 → 旧版按源分组输出（不刷新、不扩展，完整恢复旧行为）
                   │
                   ▼
回复「漫画 订阅 <编号>」→ 用展示时缓存中的漫画直接订阅（只有展示出的编号有效）
编号同时可用于「漫画 章节|阅读|下载 <编号> …」（同一份会话缓存，600s）
```

| 关键参数 | 值 |
|----------|----|
| 单源搜索超时 | 15s |
| Bangumi 解析预算 | 链级 20s（镜像回退共享，`wait_for` 强制切片） |
| 截断刷新 | 最多 5 条、单条 10s |
| 二轮探针 | 最多 3 个，每探针 × 每源 15s |
| 强命中线 | `ranking.STRONG_MATCH_THRESHOLD = 800` |
| 展示上限 | `search_display_limit`（默认 20，范围 1–50） |
| 编号缓存 | 600s TTL / 按会话上限 64（`_SEARCH_CACHE_MAX_ENTRIES`） |

**AI 工具路径（`suwayomi_search_manga`）：** 选源先用 `visible_sources_for_config` 过滤屏蔽源；默认用 `ai_max_sources`（默认 5，1–10），`search_all_sources=true` 时改用过滤后除 Local 外的全部源；每源内先排序再取 `ai_results_per_source`（默认 5）条，按 `manga_id` 跨源去重后统一排序；返回结构化 JSON（稳定 `manga_id`、`source_errors`、操作指引），不发送消息，不做 Bangumi 扩展与截断刷新。

**批量订阅路径（`search_best_match`）：** 取源后同样过滤屏蔽源；每部漫画最多串行尝试 3 个源；源内有结果即用 `rank_items` 取第 1 名返回，不再尝试后续源；不做 Bangumi 扩展 / 截断刷新 / 跨源排序（速度优先）。

**搜索选源（`search_sources` 配置组）：** `select_search_sources_for_config` 读取置顶/语言/屏蔽/上限后调用纯函数 `select_search_sources`：置顶项按显示名（`resolve_source_ref`：完整显示名 → 唯一扩展名 → 去语言后缀核心名 → 唯一前缀，或 `ID:`）解析并优先加入；自动补足按 `(语言偏好排名, 扩展多样性, API 顺序)` 排序，先覆盖不同扩展，名额未满再用变体补足；`search_source_blocklist` 只对完整源目录解析一次（`visible_sources_for_config`），用户侧等同源不存在；搜索 await 期间配置变更会在落缓存/返回前复验，避免订阅到刚被屏蔽的源。默认配置（全空 + 5）与旧逻辑逐条一致。

**漫画引用解析（属于命令层的解析入口）：** `/漫画 章节|阅读|下载 <引用>` 走 `service.resolve_manga`，
先用 `service.parse_manga_ref` 把输入分成三类：

| 输入 | 分类 | 解析 |
|---|---|---|
| `ID:151`（NFKC：`id：151` / `ＩＤ：１５１` / `ID: 151`） | `id` | `client.get_manga(151)`；失败直接报「未找到 ID:151」，不回落名称 |
| 纯数字 `3` | `index` | 插件注入的 `index_lookup(umo, "3")` 读会话搜索缓存；未命中给三类教学式报错 |
| 其他 | `name` | 订阅名子串 → 数据库标题 `includes`（原逻辑） |

- 裸数字**永不**回退成漫画 ID；`/reset`、WebUI 保存配置会清空编号缓存。开启相关度排序时编号只覆盖前 `search_display_limit` 条；关闭排序时按源分组输出全部结果并全部缓存（与旧版输出一致）。
- `取消订阅` 复用 `parse_manga_ref`，但只接受 `id` 与 `name`（`index` 直接拒绝），并在取消前校验订阅确实存在。
- `订阅` 接受 `index` 与 `id`（`ID:151` 直接 `get_manga`），名称订阅仍走 `批量订阅`；三种命令的引用集合因此互不相同，改语法时三处要一起看。
- `index_lookup` 为 `Callable[[umo, key], tuple[Manga | None, int]]`（第二项是缓存条数，用于「只有 1–N 号」提示），缓存本体仍是插件上的 `_search_cache`。

**批量订阅流程：**
```
用户输入 → batch_subscribe() → 按逗号/分号分割名称列表
          → 逐个 suwayomi.service.search_best_match() → client.search_manga()
            → 源内 rank_items 相关度选优（不再盲取第一条）
          → 检查是否已订阅 → sub_mgr.subscribe() + 快照章节水位线
          → 汇总报告（✅ 新增 / ⏭ 已存在 / ❌ 失败）
```

**订阅更新流程：**
```
updater.run_update_loop (定时) → updater.check_updates(force=True)
                              → client.update_library() (30s 超时) (触发书库更新)
                              → 遍历订阅 → 同步标题 + service.get_or_fetch_chapters() + 对比 latest_chapter_id
                              → 发现新章节 → context.send_message() 推送到各订阅者
                              → 对开启自动推送的订阅者: pusher.push_chapter_images() / pusher.push_chapter_file()
```

**后台循环生命周期：**
```
fresh startup: __init__ → asyncio.get_running_loop() 无运行中循环 → 跳过
             → on_astrbot_loaded() → _start_bg_task() 启动
hot reload:   __init__ → asyncio.get_running_loop() 已运行 → _try_start_bg_loop() → _start_bg_task()
config save:  rebuild_client() → 取消旧 bg_task → _try_start_bg_loop() → 按新间隔重启
terminate:    _bg_task.cancel() → 清理
```
`_bg_task is None` 守卫防止重复启动。

**更新机制核心方法：**

| 方法 | 职责 | 调用者 |
|------|------|--------|
| `updater.check_updates(force)` | 主更新逻辑：同步标题、拉取章节、检测新章节、推送通知 | `/漫画 更新`（force=True）、后台定时更新（force=True） |
| `service.get_or_fetch_chapters(manga_id, force)` | 章节获取：读缓存或从源拉取 | `check_updates`、`/漫画 章节`、`/漫画 阅读`、`/漫画 下载` |
| `service.get_chapter_timestamp(manga_id)` / `service.set_chapter_timestamp(manga_id)` | 管理每个漫画的章节缓存时间戳 | `get_or_fetch_chapters`、`check_updates` |
| `SubscriptionManager.update_latest_chapter(manga_id, chapter_id)` | 更新水位线（已通知到的最大章节 ID） | `check_updates` |
| `SubscriptionManager.update_title(manga_id, new_title)` | 同步漫画标题（仅在变化时写入） | `check_updates` |

**更新判断逻辑：**

```
latest_chapter_id = 当前水位线（按 manga_id 存储，不是章节编号）
for ch in chapters:
    if ch.id > latest_chapter_id:   ← 比较数据库自增 ID，不是章节编号
        标记为新章节
        更新水位线为 max(ch.id)
```

- 水位线是全局共享的（按 manga_id），不是按 UMO 隔离
- A 手动触发更新后，B 的下次更新不会重复推送已通知的章节
- 章节编号可能重复或不连续（如番外、附录），但数据库 ID 唯一递增

**各入口的缓存行为：**

| 入口 | force | 标题同步 | 章节来源 | 水位线更新 |
|------|-------|---------|---------|-----------|
| `/漫画 章节` | 使用 `service.get_or_fetch_chapters` 决定 | 否 | 缓存（过期才拉取） | 否 |
| `/漫画 章节 --刷新` | 传递 force=True | 否 | 源站 | 否 |
| `/漫画 更新` | force=True | 是 | 源站 | 是 |
| 后台定时更新 | force=True | 是 | 源站 | 是 |
| `/漫画 阅读` / `/漫画 下载` | 使用 `service.get_or_fetch_chapters` 决定 | 否 | 缓存 | 否 |

**章节缓存机制：**
- `service.get_or_fetch_chapters(client, get_kv_data, put_kv_data, config, manga_id, force=False)` 管理章节数据的缓存
- 缓存时间由 `chapter_cache_hours` 配置控制（默认 6 小时）
- `0` = 仅在 DB 为空时拉取，`-1` = 每次都从源刷新
- `force=True` 可绕过缓存（通过 `--刷新` 参数或更新检查触发）
- 每个漫画的最后拉取时间戳存储在 KV key `suwayomi_chapter_timestamps`

**阅读流程：**
```
用户输入 → read_chapter() → service.resolve_manga() (ID/名称/模糊匹配)
         → service.get_or_fetch_chapters() → service.resolve_chapter()（支持编号 / 第X话 / 第X卷 / 章节名 / ID:xxx）
         → event.send(loading hint)
         → client.fetch_chapter_pages() → 获取页面 URL 列表
         → url 模式: Comp.Image.fromURL()
         → download 模式: downloader.fetch_pages_local() + Comp.Image.fromFileSystem()
         → 逐页发送 / Comp.Node 合并转发
         → pusher.schedule_cleanup() 延迟清理临时文件
```

**下载流程：**
```
用户输入 → download_chapter() → service.resolve_manga() → service.get_or_fetch_chapters()
         → service.resolve_chapter()（支持编号 / 第X话 / 第X卷 / 章节名 / ID:xxx）
         → event.send(loading hint)
         → downloader.fetch_pages_local() → 下载所有页面到临时目录
         → pack_zip/pack_pdf/pack_cbz() → 打包为文件
         → Comp.File() 发送文件 → pusher.schedule_cleanup() 延迟清理
```

**自动推送流程：**
```
updater.check_updates() 检测到新章节 → 遍历订阅者：
  ├─ pusher.push_chapter_images() — 图片模式
  │   ├─ fetch 页面 URL client.fetch_chapter_pages()
  │   ├─ 或 downloader.fetch_pages_local()（image_fetch_mode=download）
  │   ├─ context.send_message() 发送图片/forward
  │   └─ schedule_cleanup() 清理
  └─ pusher.push_chapter_file() — 文件模式
      ├─ downloader.fetch_pages_local() 下载全部页面
      ├─ pack_zip/pack_pdf/pack_cbz() 打包
      ├─ context.send_message() 发送文件
      └─ schedule_cleanup() 清理
```

**章节列表流程：**
```
用户输入 → list_chapters() → service.resolve_manga() → service.get_or_fetch_chapters()
         → chapter_view.group_chapters()（按 scanlator 分组，最新版本在前）
         → chapter_view.build_lines()（版本头 + #N 章节行，同组重复文本才加 ID）
         → chapter_view.paginate()（按版本边界切页，每页权重上限 130）
         ├─ 卡片开启：前 4 页各渲染一张 build_chapter_card()；剩余页转文本；
         │             某页渲染失败 → 该页及后续页转文本
         └─ 纯文本：chapter_view.chunk_page() 每页切成 ≤1500 字消息
```

## 开发环境

### 前置条件

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) 包管理器
- 可访问的 Suwayomi-Server 实例（用于集成测试）

### 搭建

```bash
cd AstrBot/data/plugins/astrbot_suwayomi_server

# 安装运行时 + 开发依赖（uv 会创建 .venv）
uv sync
```

### 运行测试

```bash
# 全部测试（live 集成测试在服务器不可达时自动跳过，离线也是全绿）
uv run pytest -v

# 实时 API 集成测试（需要 Suwayomi-Server 可访问）
uv run pytest tests/test_live_api.py tests/test_live_web_api.py -v -s

# 指定自定义服务器地址（推荐：先设置环境变量避免连接默认 :4567 失败）
$env:SUWAYOMI_URL="http://your-server:9330"; uv run pytest tests/test_live_api.py tests/test_live_web_api.py -v -s

# 带认证的服务器
$env:SUWAYOMI_URL="http://your-server:9330"; $env:SUWAYOMI_AUTH_MODE="basic"; $env:SUWAYOMI_USERNAME="user"; $env:SUWAYOMI_PASSWORD="pass"; uv run pytest tests/test_live_api.py tests/test_live_web_api.py -v -s
```

### 语法检查

```bash
python -c "import ast; ast.parse(open('main.py', encoding='utf-8').read()); print('OK')"
```

## 关键设计决策

### 为什么用 GraphQL 而不是 REST？

Suwayomi-Server 同时提供 GraphQL 和 REST API，但 GraphQL 是功能完整的主接口：
- `fetchSourceManga`（搜索）仅 GraphQL 可用
- `fetchChapterPages`（获取页面 URL）仅 GraphQL 可用
- REST 是遗留接口，功能不全

### 为什么 source ID 是字符串？

Suwayomi 的 `source` 字段类型是 `LongString`（自定义标量），不是 `Long`。GraphQL 变量声明必须用 `$sid:LongString!`，JSON 传值也必须是字符串 `"524579092615598717"` 而非数字。

### 为什么用 `filter:{title:{includes:...}}` 而不是 `condition`？

该 Suwayomi 版本的 `mangas` 查询：
- `condition: {title: "..."}` — 精确匹配，不适合模糊搜索
- `filter: {title: {includes: "..."}}` — 子串匹配，适合按标题搜索

### 为什么 `@filter.on_astrbot_loaded()` 而不是在 `__init__` 中启动后台任务？

AstrBot 加载插件时调用 `__init__`，此时事件循环可能尚未运行。`asyncio.create_task()` 需要一个运行中的事件循环。`on_astrbot_loaded` 钩子在 AstrBot 完全启动后触发，确保事件循环就绪。

### 为什么 AstrBot 命令参数都是字符串？

AstrBot 的命令分发器将所有参数作为原始字符串传递，不做类型转换。类型注解 `int` / `float` 仅用于文档目的。插件需要在入口处显式 `float()` / `int()` 转换。

## 添加新命令

1. 在 `SuwayomiPlugin` 类中添加方法
2. 使用 `@manga_group.command("命令名")` 装饰器
3. 第一个参数必须是 `event: AstrMessageEvent`
4. 使用 `yield event.plain_result(...)` 返回文本
5. 使用 `yield event.chain_result([...])` 返回富媒体
6. 在方法 docstring 中写明用法（AstrBot 展示给用户）
7. 所有用户提示文本使用 `「漫画 命令名」` 格式（带空格）

## Suwayomi GraphQL API 参考

详见 [Suwayomi API 参考](suwayomi-api.md)。
