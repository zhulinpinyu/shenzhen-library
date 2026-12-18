# 深圳图书馆 Agent Skill

让 AI 编程助手直接查询深圳图书馆（含各区馆、街道社区馆和自助图书馆）的书目、当前馆藏和馆点信息。

这是一个遵循 [Agent Skills](https://agentskills.io/specification) 格式的 skill：仓库根目录的 `SKILL.md` 是技能入口，`scripts/szlib.py` 是对公开 OPAC 接口的轻量封装，`references/api.md` 记录接口细节。

## 能做什么

- 按书名、作者、ISBN、出版社、主题搜索图书
- 查看书目详情：出版社、年份、页数、价格、主题、简介
- 查询当前可外借或仅馆内阅览的副本、馆名、位置和索书号
- 查询馆点地址、电话、开放时间，按行政区或关键词筛选
- 按馆代码限定搜索范围

不需要账号、Cookie 或 API Key。只支持深圳图书馆的**图书**（`bibliosm`）数据。

## 安装

### DeepSeek Harness

```bash
git clone https://github.com/zhulinpinyu/shenzhen-library.git \
  ~/.agents/skills/shenzhen-library
```

重开会话后，DeepSeek Harness 会从 `~/.agents/skills` 重新发现这个 skill。

### 通用 Agent Skills CLI

需要 Node.js 22.20+ 与 `npx`。

```bash
npx skills add zhulinpinyu/shenzhen-library -g
```

安装到指定助手，例如 Claude Code：

```bash
npx skills add zhulinpinyu/shenzhen-library -g -a claude-code -y
```

### 手动安装

克隆到对应助手的 skills 目录即可。OpenCode 及任何读取 `~/.agents/skills` 的助手：

```bash
git clone https://github.com/zhulinpinyu/shenzhen-library.git \
  ~/.agents/skills/shenzhen-library
```

Claude Code 使用 `~/.claude/skills/shenzhen-library`，Codex 使用 `~/.codex/skills/shenzhen-library`。安装后重开会话，让助手重新发现 skill；也可以要求助手显式调用 `shenzhen-library`。

只依赖 Python 3.8+，不需要安装 Python 包。

## 直接运行脚本

```bash
# 搜索
python3 scripts/szlib.py search "三体" --limit 5
python3 scripts/szlib.py search "刘慈欣" --field author
python3 scripts/szlib.py search "978-7-5753-0280-7" --field isbn

# 详情与馆藏
python3 scripts/szlib.py book 7009485
python3 scripts/szlib.py holdings 7009485
python3 scripts/szlib.py holdings 7009485 --library 044008

# 分馆与地址
python3 scripts/szlib.py libraries --district 南山区 --limit 10
python3 scripts/szlib.py libraries --keyword "中心馆" --active-only
```

每个命令都输出 JSON。脚本会为每个候选给出 `record_id`，后续详情与馆藏都用这个值；搜索结果里的 `id` 是另一个内部标识，不用于详情接口。

## 对话示例

- “帮我看看《三体》在深圳图书馆哪些馆能借。”
- “ISBN 978-7-5753-0280-7 这本书现在有馆藏吗？”
- “刘慈欣的书最近有哪些版本？”
- “南山区有哪些图书馆？开放时间是什么？”
- “福田区图书馆能借到《让大象飞》吗？”

助手的工作顺序是：先锁定书目版本，查当前馆藏，再按需查详情和馆点信息。只有 `holdings` 返回的 `loanable` 才表示当前可外借，`reading_only` 表示仅馆内阅览。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

单元测试使用固定样本，不访问网络。

## 数据与限制

- 数据来自深圳图书馆公开 OPAC 接口，是调用时的快照，可能随借还和开放安排变化。
- 项目不是深圳图书馆官方发布，也不保证接口长期不变或服务可用。
- 只查图书；不包含期刊论文、数据库文章或电子书全文。
- 不发送或保存 Cookie、登录态、账号信息。使用公开接口时请保持克制，不要批量抓取整站。
- 接口和字段的实测日期、参数说明、已知差异见 [`references/api.md`](references/api.md)。

## License

[MIT](LICENSE)
