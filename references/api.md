# 深圳图书馆 OPAC 接口参考

这份文档记录 `scripts/szlib.py` 依赖的公开接口、字段和已知限制。接口于 2026-12-18 实测可用；页面与接口归深圳图书馆所有，后续可能变化。

所有路径都不需要账号、Cookie、登录态或 API Key。不要从浏览器复制 `JSESSIONID` 等会话信息到脚本或仓库中。

## 接口一览

| 用途 | 方法 | 路径 |
| --- | --- | --- |
| 书目搜索 | GET | `/api/opacservice/getQueryResult` |
| 书目详情 | GET | `/api/opacservice/getBookDetail` |
| 当前馆藏 | GET | `/api/opacservice/getpreholding` |
| 搜索自动提示 | GET | `/api/opacservice/getAutoComplete` |
| 馆点列表 | POST | `/m/peripheLibrary/getSelfLibList.jsp` |

基地址：`https://www.szlib.org.cn`。脚本使用的公共请求头只有浏览器 User-Agent、Accept 和 Accept-Language；馆点列表另外带 `Origin`、`Referer` 与 `X-Requested-With`。

## 1. 书目搜索

```text
GET /api/opacservice/getQueryResult
  ?v_index=title
  &v_value=三体
  &library=all
  &v_tablearray=bibliosm
  &sortfield=ptitle
  &sorttype=desc
  &pageNum=10
  &v_page=1
```

| 参数 | 含义 |
| --- | --- |
| `v_index` | `title`、`author`、`isbn`、`publisher`、`subject`、`all`。实测 `all` 是不分字段的搜索，不能替代 `isbn` 精确检索。 |
| `v_value` | 搜索词，UTF-8 URL 编码。 |
| `library` | `all` 或馆代码，如 `044005`。该参数会影响搜索命中集合。 |
| `v_tablearray` | 本书目检索固定为 `bibliosm`（图书）。 |
| `sortfield` / `sorttype` | 脚本沿用站点的 `ptitle` + `desc`。 |
| `pageNum` | **每页条数**，不是页码。接口允许较大的值；脚本上限 100。 |
| `v_page` | **页码**，从 1 开始。 |
| `v_startpubyear` / `v_endpubyear` | 可选起止出版年。只给一个边界也可用。 |

响应结构：

```json
{
  "data": {
    "numFound": 146,
    "docs": [
      {
        "recordid": 7009485,
        "id": "10951576",
        "ptitle": "三体",
        "u_title": "三体=...",
        "author": "刘慈欣",
        "publisher": "译林出版社",
        "publishyear": "2025",
        "isbn": "9787575302807",
        "callno": "J228.2/5690",
        "cover_path": "https://..."
      }
    ]
  }
}
```

关键点：

- 详情和馆藏使用 `recordid`；`id` 是另一个内部标识，传入详情接口会得到空书目。
- 脚本把 `ptitle` 作为 `title`，把 `u_title` 作为 `full_title`；`publishyear` 在搜索结果中通常只有四位年份。
- 馆代码可用 `libraries` 命令获取；`all` 表示全部馆。

## 2. 书目详情

```text
GET /api/opacservice/getBookDetail?metaId=7009485&metaTable=bibliosm&client_id=t1
```

| 参数 | 含义 |
| --- | --- |
| `metaId` | 搜索结果的 `recordid`。 |
| `metaTable` | 固定 `bibliosm`。 |
| `client_id` | 固定 `t1`。 |

详情包含 `title`、`author`、`publish`、`publishyear`、`callno`、`series`、`page`、`price`、`subject`、`classno`、`abstract`、`isPreloan`、`isSTZPreloan`、`isbn`、`img`、`districtList`、`CanLoanBook`、`BorrowedBook`。

脚本的映射：

- `publish` → `publication`；从 `publish` 提取四位年份 → `year`。
- `abstract` → `summary`。
- `img` → `cover_url`。
- 详情中的 `districtList`、`CanLoanBook`、`BorrowedBook` 不用于“当前可借”判断；可借状态以 `getpreholding` 为准。
- `metaId` 不合法时，接口可能仍返回 HTTP 200，但 `title` 和 `isbn` 为空。脚本会把这种情况当作“未找到书目”。

### 馆藏视图差异

2026-12-18 实测 `record 7009485` 时，详情接口的 `CanLoanBook` 有 17 组，而 `getpreholding` 的 `CanLoanBook` 有 4 组。两个接口看起来来自不同的缓存或统计口径。`szlib.py` 把详情只用于书目元数据，把 `getpreholding` 用于当前可借/仅阅览判断，不混用两套数字。若以后要修改，先决定以哪个接口为准，并保留这个区别。

## 3. 当前馆藏

```text
GET /api/opacservice/getpreholding?metaTable=bibliosm&metaId=7009485&library=all&client_id=t1
```

| 参数 | 含义 |
| --- | --- |
| `metaTable` | 固定 `bibliosm`。 |
| `metaId` | 搜索结果的 `recordid`。 |
| `library` | 脚本固定传 `all`，然后在本地按 `--library` 过滤。实测服务端没有可靠地按该参数缩小结果。 |
| `client_id` | 固定 `t1`。 |

响应通常包含：

- `CanLoanBook[]`：可外借馆藏组，每组含 `serviceaddr`（馆代码）、`serviceaddrnotes`（馆名）、`recordList[]`。
- `OnlyReadBook[]`：仅阅览馆藏组，可选。
- `districtList[]`：馆代码与馆名列表，脚本不使用。

每个 `recordList` 元素通常含 `barcode`、`callno`、`local`，分别映射为 `barcode`、`call_number`、`location`。

如果数组为空，只能说明接口当前没有返回可外借或仅阅览副本；该书可能全部借出，也可能没有馆藏。不要把“无返回”改写成“从未收藏”。

## 4. 搜索自动提示

```text
GET /api/opacservice/getAutoComplete
  ?v_index=title&v_value=模型&library=all&v_tablearray=bibliosm
  &sortfield=ptitle&sorttype=desc&v_page=1&pageNum=20
```

响应 `data[]` 每项含 `value`、`u_title`、`bookURL`、`cover_path`。脚本直接保留这些值，不把提示结果当成完整书目，也不据此判断馆藏。

## 5. 馆点列表

```text
POST /m/peripheLibrary/getSelfLibList.jsp
Content-Type: application/x-www-form-urlencoded
```

表单字段：

| 字段 | 说明 |
| --- | --- |
| `sitType` | 脚本固定传 `1,2,3`。2026-12-18 的返回数量分别为 11、851、395。注意 `sitType` 不是“主馆/分馆”的语义标签：深圳图书馆北馆的 `sitType` 是 2。 |
| `district` | 实测传行政区没有缩小结果；脚本传空字符串，再在本地筛选。 |
| `keyword` | 服务端支持按名称过滤；脚本为了在名称、地址、区、馆代码和电话上统一做子串匹配，传空字符串后在本地筛选。 |
| `rand` | 随机小数，脚本用于避免缓存。 |

响应 `data.ServiceAddrList[]` 的字段：

| 原始字段 | 脚本字段 |
| --- | --- |
| `code` | `code` |
| `notes` | `name` |
| `district` | `district` |
| `addr` | `address` |
| `sitType` | `site_type`（保留原始代码） |
| `status` | `status`；`status == "1"` 另存为 `active` |
| `phone` | `phone` |
| `ServiceTime` | `hours` |
| `Coordinate` | `coordinates` |
| `PreLoan` | `preloan` |

`status` 和 `sitType` 都按接口原值保留；不要自行推断未文档化的等级或开放状态。`active_only` 只依据 `status == "1"`。

## 脚本行为

- 只依赖 Python 标准库，Python 3.8+。
- 请求超时 25 秒；对 429/5xx 和网络错误最多重试 2 次，指数退避从 0.8 秒开始。
- 不读取或发送 Cookie。不要添加会话 Cookie 或把浏览器导出的请求头提交到仓库。
- 成功后向 stdout 写 UTF-8 JSON；失败时向 stderr 写一行 JSON，退出码为 1。
- 检索、详情、馆藏和提示命令各发一次 HTTP 请求；馆点列表发一次 POST，然后在本地过滤。
