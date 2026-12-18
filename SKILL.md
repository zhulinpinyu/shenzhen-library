---
name: shenzhen-library
description: 深圳图书馆（Shenzhen Library / 深图）图书检索与馆藏查询：按书名、作者、ISBN、出版社、主题找书，查看书目详情、判断当前可外借或仅阅览馆藏，以及查询各馆地址和开放时间。用户提到深圳图书馆、深图、Shenzhen Library、查某本书在哪个馆能借、馆藏/在馆状态或分馆地址时使用。
license: MIT
compatibility: Requires Python 3.8+ and network access to szlib.org.cn. No account, Cookie, or API key is needed.
metadata:
  version: "1.0.0"
  repository: "https://github.com/zhulinpinyu/shenzhen-library"
---

# 深圳图书馆图书检索

用深圳图书馆公开 OPAC 接口查找图书、确认当前馆藏和定位分馆。所有命令输出 JSON，不需要登录或 API Key。

在技能目录运行命令；入口脚本是 `scripts/szlib.py`。完整的原始接口、字段映射和已知限制见 `references/api.md`，只在修改脚本或排查接口问题时读取。

## 工作流程

1. **锁定书目。** 先用 `search` 找到候选，再取 `record_id`。标题、作者、ISBN、出版社、主题都可以搜；ISBN 用 `--field isbn`，不确定字段时用 `--field all`。ISBN 检索无结果时，换 `title` 或 `author` 再试，不要直接下结论。如果命中多个明显不同的版本，先列出候选并让用户确认；用户说“任意版本”时，再检查最匹配的前几条。**详情与馆藏都使用 `record_id`，不要使用搜索结果里的 `id`。** 完成标准：锁定一个 `record_id`，或明确告知没有匹配书目。
2. **查当前馆藏。** 对锁定的 `record_id` 运行 `holdings`。`status: loanable` 表示当前可外借，`status: reading_only` 表示仅馆内阅览；两者不要混在一起。完成标准：拿到每个馆的状态、副本数和具体位置，或确认接口当前没有返回副本。
3. **按需补充详情。** 用户需要出版信息、页数、价格、主题或简介时，再运行 `book`。不需要详情时不必调用。
4. **按需找分馆。** 用户提到具体分馆、行政区或“附近哪家馆”时，运行 `libraries`。用返回的馆代码配合 `--library` 缩小馆藏结果；需要地址、电话和开放时间时，直接把对应字段写进回答。完成标准：涉及的分馆信息与馆藏结果对得上。

## 命令

```bash
# 搜索书目（默认标题、每页 10 条）
python3 scripts/szlib.py search "三体" --limit 5
python3 scripts/szlib.py search "刘慈欣" --field author
python3 scripts/szlib.py search "978-7-5753-0280-7" --field isbn
python3 scripts/szlib.py search "科学幻想小说" --field subject --from-year 2020

# 指定馆藏搜索；馆代码由 libraries 返回
python3 scripts/szlib.py search "三体" --library 044005

# 书目详情（接受 record_id 或详情页 URL）
python3 scripts/szlib.py book 7009485

# 当前馆藏；可按馆代码过滤
python3 scripts/szlib.py holdings 7009485
python3 scripts/szlib.py holdings 7009485 --library 044008

# 自动补全、分馆查询
python3 scripts/szlib.py suggest "模型" --limit 5
python3 scripts/szlib.py libraries --district 南山区 --limit 10
python3 scripts/szlib.py libraries --keyword "中心馆" --active-only
```

- `search` 的 `--page` 是页码，`--limit` 是每页条数（接口字段名分别是 `v_page` 和 `pageNum`）。`page` 从 1 开始；`limit` 最大 100。
- `libraries` 默认返回前 20 条，最多 200 条。用 `--district`、`--keyword` 和 `--active-only` 缩小范围；结果里的 `active` 来自接口的 `status=1`。`site_type` 是接口原值，不用于判断馆点等级。
- `libraries` 不支持分页。需要找具体馆点时先按名称或行政区过滤，再提高 `--limit`。

## 输出要点

- `search`：`total`、`results[]`，每条含 `record_id`、`title`、`full_title`、`author`、`publisher`、`year`、`isbn`、`call_number`。
- `book`：`book` 含 `publication`、`year`、`pages`、`price`、`subject`、`summary`、`preloan` 等。
- `holdings`：`summary` 汇总副本数；`holdings[]` 每项有 `library_code`、`library_name`、`status`、`items[]`，副本含 `call_number`、`location`、`barcode`。
- `libraries`：`libraries[]` 含 `code`、`name`、`district`、`address`、`phone`、`hours`、`active`、`site_type`。
- 出错时退出码为 1，stderr 是 `{"ok": false, "error": ...}`。不要吞掉错误后给出猜测结果。

## 回答用户时

先回答核心问题（能不能借、在哪个馆），再给版本信息和依据：

- 写明判断基于“当前接口快照”，并区分**可外借**和**仅阅览**。不要只报一个总副本数。
- 给出馆名、馆藏位置和索书号；多馆可借时，优先列出用户所在区或用户点名的馆，再列其他馆。
- 如果 `holdings` 为空，表述为“当前接口没有返回可外借或仅阅览副本，可能都已借出”，不要说“深圳图书馆没有这本书”。需要确认是否曾经收藏时，再查 `book` 或联系馆方。
- 如果用户问的是“去哪个馆”，同时给出地址或开放时间；到访前库存可能变化，提醒用户出发前再确认。
- 除非用户要求原始数据，否则用简洁的中文列表或表格回答，不要把整段 JSON 直接贴出来。

查询图书时，回答至少应包含：书目版本、当前可借/仅阅览状态、副本数、馆名与位置。这个标准用于判断回答是否完整。

## 边界

- 覆盖的是图书（`bibliosm`），不包含期刊论文、数据库文章或电子书全文。
- 搜索的 `library` 过滤会限制结果；`holdings` 的 `--library` 是拿到全量当前馆藏后的本地过滤，不会改变“哪些馆有副本”的事实。
- 只使用公开接口，不发送或保存 Cookie、登录态或个人信息。保持最少请求；不要循环抓取整站。
- 接口可能调整或暂时不可用；遇到超时或非 JSON 响应时，如实说明并建议稍后重试，不要编造馆藏。
