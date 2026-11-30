# 章节列表按版本分组 + 分页 设计

日期：2026-11-30
状态：待评审（v2）

## 背景

`/漫画 章节` 现在把 Suwayomi 返回的章节按 `sourceOrder` 升序平铺。对于存在多个
`scanlator`（连载 / 单行本 / 其它汉化版 / 番外篇）的漫画，源站会把不同版本交错
在同一个 `sourceOrder` 区间里，于是编号从 38 跳到 1 再回到 1，读者无法判断某一行
属于哪个版本。

以生产数据 manga 106《想吃掉我的非人少女》为例（2026-11-30 实测）：

| 版本 | 条数 | sourceOrder | 最近更新 |
|------|------|-------------|----------|
| 连载 | 95 | 24–118 | 2026-11-28 |
| 单行本 | 10 | 14–23 | 2026-07-19 |
| 其它汉化版 | 12 | 1–12 | 2025-05-27 |
| 番外篇 | 1 | 13 | 2025-04-02 |

现在升序输出即：其它汉化版第38–48话 → 番外 → 单行本第1–10卷 → 连载第1–61话。

另一个副作用：`fmt_chapter_label` 的 `num_counts` 按全量计数，`#1` 出现 5 次，
几乎每行都拖一个 `(ID:xxxx)`，行高翻倍。

## 目标

1. 一次性展示全部版本，不隐藏任何版本（弃坑版本的更新可能落在别的汉化组）。
2. 版本内按源站顺序连续排列，版本之间有明确的视觉/文本分界。
3. 列表与卡片自动分页，换页不丢上下文（组头重复、不出现孤行组头）。
4. 保持 `/漫画 阅读` / `/漫画 下载` 的选择路径可用，同名章节在候选里能区分版本。

## 非目标

- 不引入翻页命令：多页时沿用现状“分多次自动发送”，不新增 `--页`。
- 不改变 `/漫画 阅读` / `/漫画 下载` 的章节选择语法（不新增 `连载:45`）。
- 不改变搜索、订阅、推送、AI 搜索的行为（AI 工具只多返回一个字段）。
- 不引入新的用户配置项。
- 不重做其他卡片（搜索、订阅、更新）的布局。

## 约束与现状

- `scanlator` 是 Suwayomi `ChapterType` 的正式字段，已存在于服务器数据库；
  插件两条查询（`client.get_chapters` 的 DB 查询与 `fetch_chapters` 的 mutation）
  都没有取它，`Chapter` dataclass 也没有。
- 章节数据每次从 Suwayomi 读取，不走 AstrBot KV 缓存，因此加字段不需要数据迁移。
- 文本与卡片是两条渲染路径：卡片走 `cards.build_chapter_cards`，文本在 `main`
  里按 1500 字符切块。两条路径共用同一套分页结果。
- 现状：最多发送 `MAX_CHAPTER_CARDS = 4` 张卡片，其余行拼成文本尾部发送。
  本设计保留这个“卡片上限 + 文本补齐”的投递方式，只把分页改成按版本边界。
- 卡片缓存 `CardCache` 以 tmpldata 的 sha1 为键，分页后每页 tmpldata 不同，缓存按页生效。

## 已实测的卡片布局（本机 T2I http://100.87.49.15:9105）

维持现有 3 列 / 24px 布局（产品判断：现在的手机屏幕完全可读）。manga 106 的
118 条 + 4 个两行组头 = 1 页，1584×4198，与现状尺寸一致。

原型图：

- `C:\Users\Administrator\AppData\Local\Temp\opencode\chapter_card_spike7.jpg`
  （3 列 / 24px / 保留 `#num` / 组头带话数 / 表头恢复最近更新与简介，1584×4198）

已验证的细节：

- 组头做成浅蓝圆角条：第一行 `▼ 连载`，第二行 `95 话 · 更新 11-28`（18px 灰）。
  一行放不下“名称 + 话数 + 日期”，两行是必要的；18px 是为了让
  `12 话 · 更新 2025-05-27` 这种最长的跨年行仍留有余量（19px 时会贴边）。
- 组跨列时在下一列顶部重复虚线灰字 `连载（续）`，视觉弱于正式组头；它同时让
  三列首行对齐。
- 章节行始终保留 `#N` 前缀（`#17 第17话`），作为快速扫读的锚点。
- `(ID:x)` 只在**同组内最终显示文本完全重复**时出现。
- 分页必须在版本边界切，否则会出现只有几行内容的尾巴页。

## 方案

只有一种可行路线：客户端按 `scanlator` 分组。Suwayomi 的章节查询不支持按
`scanlator` 过滤，逐版本多次请求既慢又会重复走源站；服务端也没有分组视图接口。

### 1. 数据层

- `Chapter` 增加 `scanlator: str = ""`；`from_dict` 读取并 `strip()`。
- `client.get_chapters` 与 `client.fetch_chapters` 的 GraphQL 字段列表加入 `scanlator`。
- `ai_service.chapter_to_agent_dict` 增加 `scanlator`，让 Agent 能区分版本。

### 2. 新模块 `suwayomi/chapter_view.py`

纯数据、无网络，文本与卡片共用：

```python
CHAPTER_PAGE_WEIGHT = 130     # 每页权重预算（等于一张卡片的容量）
MAX_CARD_PAGES = 4            # 沿用 MAX_CHAPTER_CARDS：超过后改发文本页
CARD_COLUMNS = 3              # 章节卡片列数（现有值）

@dataclass
class ChapterGroup:
    name: str                 # 空 scanlator → "未标注"
    chapters: list[Chapter]   # 组内按 source_order 升序
    latest_upload: int        # 组内最大 upload_date

@dataclass
class ChapterLine:
    kind: str                 # "group" | "ghost" | "line"
    text: str                 # 已 sanitize，未转义
    meta: str = ""            # 组头第二行（日期）/ 行的 ID 标注
    chapter_id: int = 0
    group: str = ""           # 所属组名，供续页/续列重复组头

def group_chapters(chapters) -> list[ChapterGroup]
def build_lines(groups) -> list[ChapterLine]
def paginate(lines) -> list[list[ChapterLine]]
def fmt_upload_date(ts) -> str
```

**组排序**：`latest_upload` 降序；相同则按组内最大 `source_order` 降序；再按组名
升序保证稳定。这样活跃版本永远在最上面。

**组内排序**：`source_order` 升序（与源站阅读顺序一致，番外/贺图留在原位）。

**行格式**：

- 组头：第一行 `▼ 连载`，第二行 `95 话 · 更新 11-28`（单位统一用“话”，不区分卷）。
- 章节：始终 `#17 第17话` / `#5 番外5（47.5）`。Suwayomi 的 `isDownloaded` 与插件自身的打包下载无关，列表不展示该状态。
- ID 标注：仅当**同组内**最终显示文本完全重复时，追加 ` (ID:123)`；跨组重复不标注，
  由组头和续标题提供上下文。
- 只有 1 个版本时不输出组头，行为接近现状。

**权重**：组头 1.7、续标题 1.0、普通行 1.0、带 ID 行 1.7（与现有
`_row_weight` 一致，续标题是单行）。

**日期显示**：Suwayomi 的 `uploadDate` 是 epoch 毫秒（生产数据为 13 位），但
测试夹具与部分旧数据可能是秒。统一用 `chapter_view.fmt_upload_date(ts)`：

- `ts >= 1e11` 视为毫秒，`1e9 <= ts < 1e11` 视为秒，其余视为未知。
- 用服务器本地时区（`time.localtime`）：与当前年份相同显示 `%m-%d`，
  跨年份显示 `%Y-%m-%d`。
- 未知（0 / 非法值）返回空串，组头第二行只显示 `95 话`。
- 排序时：有日期的版本按日期降序在前，无日期的版本排在后，组内最大
  `source_order` 降序，再按组名升序。

### 3. 分页

按“尽量不切断版本”贪心装箱，版本本身超过一页预算时才在版本内部均衡切分：

1. 依次取版本；若该版本整组能放进当前页剩余预算，追加。
2. 放不进但整组 ≤ 一页预算：结束当前页，以该版本开新页。
3. 整组 > 一页预算：结束当前页；把该版本的行均衡切成
   `ceil(组权重 / 预算)` 页（每页约等重）。
4. 任何一页以组头结尾时，把组头移到下一页（防止孤行）。
5. 页首处于某版本中间时，插入 `▼ 连载（续）`；列首同理（卡片渲染阶段处理）。

结果：manga 106 → 1 页。版本特别多的漫画会得到多个完整页，而不是一条长尾。

**投递方式（沿用现状，无翻页命令）**：

- 卡片路径：前 `min(MAX_CARD_PAGES, 总页数)` 页每页一张卡片，依次发送；
  剩余页改发文本，每页按 1500 字符切消息。卡片渲染失败时，失败页及后续页改走
  文本，已发送的卡片不重发。
- 纯文本路径：所有页都按文本发送，每页按 1500 字符切消息。
- 页码只用于让多页消息可区分，不提供跳页指令。

### 4. 卡片渲染

- 一页 = 一张卡片。3 列、行字号 24px、组头 23/18px、续标题 21px 灰。
- 第一页沿用原有 `manga-card` 头部：封面、标题、`源名 · 共 N 话`、`最近更新 <最后一条章节的完整名称>` 标签，以及简介。
  “最近更新”取 `source_order` 最大的一条（与旧逻辑同一条），名称优先，
  名称为空时用 `第N话`；manga 106 会显示 `最近更新 番外8`。
- 第 2 页起使用现有 `mini-head`（小封面 + `章节续 (2/3)`）。
- “xx 个版本”这类聚合信息不再显示；每个版本的话数在组头第二行。
- 组头在列顶重复：渲染前列时若首行不是组头且该列处于某版本中间，插入续标题。
- 模板 `CARD_TEMPLATE` 的 `chapter` 分支支持 `line.group` / `line.ghost`：
  组头渲染为 `.row-group`（浅蓝条），续标题渲染为 `.row-group.ghost`（虚线分隔，
  无底色，灰字）。
- `build_chapter_cards(manga, page_lines)` 改为接收 `ChapterLine` 列表并返回
  单张卡片 tmpldata；不再返回 `tail`（尾部文本由分页结果直接生成）。
- `CHAPTER_LINES_PER_CARD` / `MAX_CHAPTER_CARDS` 由
  `chapter_view.CHAPTER_PAGE_WEIGHT` / `MAX_CARD_PAGES` 取代（数值沿用 130 / 4）。

### 5. 文本回退

- 每页一条或多条消息，消息头：
  `📖「想吃掉我的非人少女」- 拷贝漫画 章节列表（共 118 话）· 第 1/3 页`
  （保留“章节列表”与“共 N 话”；单页时省略页码）。
- 页体沿用 `▼ 连载` / `95 话 · 更新 11-28` 与缩进两格的章节行。
- 单页超过 1500 字符时继续按现有规则切消息；后续消息头加 `（续 2/2）`，若切点
  落在版本中间则重复 `▼ 连载（续）`。
- 第一页沿用封面附带的 `Comp.Image + Plain` 链路；后续页用 `event.send`。
- 卡片路径超出的页直接复用同一套文本页。

### 6. 阅读 / 下载候选

`service._chapter_choice_line` 在行尾加版本名（有 `scanlator` 时）：

```
  #45 第45话 · 连载 (ID:443)
  #45 第45话 · 其它汉化版 (ID:522)
```

`fmt_chapter_label` 保持现有签名与“按编号撞车加 ID”的行为，供推送通知复用；
新的列表行规则放在 `chapter_view`，两者互不影响。

### 7. AI 工具

- `chapter_to_agent_dict` 增加 `scanlator`。
- `_select_chapter_candidates` 的歧义提示保持“用 chapter_id 选择”，返回体已带版本，
  Agent 可向用户复述版本。

## 边界情况

- `scanlator` 为空/纯空白 → 归入 `未标注` 组。
- `scanlator` 含换行/控制符 → 过 `sanitize_for_message(limit=20)`。
- 全部章节只属于一个版本 → 不渲染组头。
- 章节数为 0 → 现有“暂无章节”路径不变。
- 仅 1 页 → 不显示页码，行为接近现状。
- 某页卡片渲染失败 → 该页及后续页改走文本，已发送的卡片不重发。

## 测试点

新增 `tests/test_chapter_view.py`：

- `group_chapters`：按最近更新降序、组内 source_order 升序、空 scanlator → 未标注。
- `build_lines`：`#N` 前缀始终保留、同组内显示文本重复才加 ID、单版本不产生组头、
  组头第二行为 `95 话 · 更新 11-28`（跨年为 `95 话 · 更新 2025-05-27`，
  未知日期只显示 `95 话`）。
- `paginate`：整组装箱、超预算组内部均衡、以组头结尾的页会被移走、页权重 ≤ 预算、
  manga 106 形状的数据得到 1 页。
- `fmt_upload_date`：毫秒与秒两种输入得到同一日期；同年 `%m-%d`、跨年 `%Y-%m-%d`；
  0/非法值返回空串。断言与 `time.strftime(..., time.localtime(x))` 对齐，避免依赖时区。

`tests/test_cards.py`：单页卡片列数/转义/组头与续标题行/表头 meta 与“最近更新”
标签/无 tail。

`tests/test_list_chapters.py`：

- 默认发送 1..4 页卡片，超过 4 页时剩余页改发文本。
- 单页时不显示页码；多页时卡片与文本页头页码一致。
- 卡片失败时该页及后续页回退文本，已发卡片不重发。
- 封面只附在第一条消息。

`tests/test_models.py`、`tests/test_ai_service.py`：`scanlator` 解析与输出。

`tests/test_live_api.py`：不写死 manga id。先从库里用 `client.get_chapters`
（只读数据库，不触发源站抓取）找出第一个含 ≥2 个 `scanlator` 的漫画；找不到就
`pytest.skip`。找到后断言版本分组顺序、组头行、页数。服务器不可达时按现有
3 秒探活自动跳过。

## 文档更新

- `README.md`：`/漫画 章节` 命令说明（版本分组）。
- `main.py`：`list_chapters` docstring 与 `/漫画 帮助` 文本。
- `AGENTS.md`：架构图与 Key Helpers 加入 `chapter_view`；重写 quirk #8 的
  “重复章节号”描述；新增“章节列表按版本分组” quirk；测试文件清单。
- `docs/dev/development.md`：模块说明与数据流。
- `docs/dev/suwayomi-api.md`：`Chapter.scanlator`。
- `CHANGELOG.md`：功能条目。

## 留给实现者的决定

- 组头/续标题的具体 CSS 间距可微调（原型已给出可用值）。
- 是否保留 `CHAPTER_LINES_PER_CARD` 作为兼容别名（若没有外部引用可删除）。
- 文本页内 1500 字符切分点的具体选择（不得把组头留在消息末尾）。
