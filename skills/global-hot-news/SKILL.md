---
name: global-hot-news
description: 全球热点新闻速览：抓 The Hear 20 国头版头条 + 国内热搜与主流媒体，产出带来源链接的中文简报。用户问「今天全球有什么热点」「今天有什么新闻」「国际新闻」「各国头条都在报什么」「世界/外面发生了什么」「全球新闻」「global news / world news today」时用。
version: "1.1.0"
---

# Global Hot News（全球热点速览）

一次抓两份原料：**The Hear** 的 20 国头版头条（每国 12–39 家媒体，含中国）
和**国内源**（微博热搜、腾讯新闻、华尔街见闻、少数派、InfoQ 中文）+ 一处
国际补充（France 24），组织成一份带来源链接的中文简报，直接在对话里给出。

配套脚本 `scripts/fetch_news.py` 零依赖（只用标准库），`python3` 直接跑。
并发抓取 + 超时重试：13 个源默认配置实测约 0.5 秒。

## 何时用 / 何时不用

用：用户想看**当下世界在发生什么**——国际时政头条、各国媒体各自把什么当头条、
和国内热点对照。

不用：

- 只问 AI 圈动态 → `ai-hot-daily`
- 只要 GitHub / arXiv / 技术博客 → `daily-tech-intel`
- 已经在聊某一条具体新闻、要深挖细节 → 直接 web_search / web_extract 追原文，
  不必跑全量抓取
- 要某一天的**历史**新闻：本脚本只抓「当下」快照，不能回填历史日期，如实告知

## 第一步：抓取

```bash
python3 scripts/fetch_news.py                                      # 默认热区 7 国 + 国内 5 源 + France 24
python3 scripts/fetch_news.py --check                              # 源健康检查（文本，<1s；有失败 exit 1）
python3 scripts/fetch_news.py --countries us,china,uk --limit 5    # 指定国家
python3 scripts/fetch_news.py --countries all --sources hear --limit 3  # 全部 20 国
python3 scripts/fetch_news.py --sources cn --limit 8               # 只要国内源（不带 hear）
python3 scripts/fetch_news.py --hours 24 --timeout 10 --workers 8  # 只保留 24h 内；调超时/并发
python3 scripts/fetch_news.py --list                               # 列国家键与源键
```

- `--sources` 分组：`hear`（全球头条）/ `cn`（国内）/ `intl`（国际），可逗号组合；
  默认 `hear,cn,intl`。`both`=cn+intl，`all`=hear+cn+intl。
- `--countries`：国家键列表；`all`=全部 20 国；`none`=不抓 hear。不写时默认热区
  （china/us/uk/russia/ukraine/israel/iran）。
- `--hours`（默认 48）：只保留 N 小时内的条目（作用于 cn/intl 带 `time` 的条目；
  无时间/解析失败保留，0=不过滤）。Hear 是当前头版快照，不按小时过滤。
- `--timeout`（默认 12s）、`--retries`（默认 1）、`--workers`（默认 8）：网络抖动时自动重试一次。

选国家的判据：用户点名了照办；没点名就先扫默认热区
（china/us/uk/russia/ukraine/israel/iran），看完头条判断当天焦点，
需要再补一轮其他国家键（`--list` 给出全部 20 国）。多跑一两轮代价很低。

输出 JSON 字段：`hear.<国家>.headlines[]`（`source`/`headline`/`subtitle`/`link`/`captured_at`）
与 `hear.<国家>.ai_overview`（AI 概述）、`cn.<源>.items[]`、`intl.<源>.items[]`、
`hours`/`elapsed_ms`/`fetched_at`、`errors[]`。RSS 类源（少数派/InfoQ/France 24）
带 `digest`（摘要，可能为空）；所有 `time` 均为原始发布时间串。
**先看 `errors`**：非空说明有源这轮没拿到；大面积失败先跑 `--check` 判断是不是全网抖动。

## 第二步：读原文，再动笔

- 非英语头条是原文（俄语、乌克兰语、希伯来语、波斯语…），**译成中文**，
  人名地名用通行译名，需要时括号附原文；**不确定的译名保留原文音译（附原文），不臆造**
- `ai_overview` 是 AI 生成的解释层，**头条原文才是事实源**：两者冲突时以原文为准，
  不把概述里的内容当事实写
- 同一事件被多国报道时**并列写各国框架**——谁把它当头条、措辞差在哪。
  这个对照本身就是产出，不要合成一个「中立版本」
- 头条只有一行，判断不了细节时标「（标题层面）」，不补脑细节
- 国内条目有 `digest` 时可用它补一句说明；仍以链接原文为准
- 条目的 `time` 明显超 48 小时（或早于用户指定的时间范围）就不用，不拿旧闻顶替

## 第三步：产出简报（对话内，纯文本）

骨架：

```
全球热点速览 YYYY-MM-DD
今日焦点：<一句/两条，点出当天最值得看的 1~2 件事>

一、全球头条

1、<事件> —— <一到三句：发生了什么、各方怎么说>
   美 <媒体名>：「<头条译>」https://…
   俄 <媒体名>：「<头条译>」https://…

2、<事件> —— …

二、国内热点

1、<事件> —— <说明>（来源：<源名> https://…）

2、<事件> —— …
```

排版与内容要求：

- 纯文本输出，不用 Markdown 表格、星号、井号标题——所在 CLI 不渲染 Markdown，
  符号会原样显示
- `今日焦点` 选当天多国/多源同时报道或影响最大的一两件事，一句话；没有明确焦点可省略
- **选材判据**（按重要性排序）：多国/多源同时报道 > 突发或新进展 > 影响面大；
  跳过广告、娱乐八卦、标题党、无来源链接的孤条，宁缺毋滥
- 每条带**来源名 + 完整 URL**（The Hear 的头条用 `link`，国内源用 `url`）。
  个别源本轮没给 `link`（如 RIA Novosti、FAZ）：优先换同国其他有链接的头条；
  事件非写不可时保留，并在该条末尾标「（该源未提供链接）」
- 数量：全球头条 5–8 条、国内热点 5–8 条，按重要性排序
- **同事件合并**：同一事件的多国头条收在同一序号下（缩进行列出），不拆成多条；
  同一国内事件在多个源出现时也合并为一条，来源并列（如「来源：微博热搜 …；腾讯新闻 …」）
- 有 `time` 的条目可在来源名后括注 `MM-DD`（或 `MM-DD HH:MM`）帮助判断时效，不强制
- 数字、人名、地名照抄抓到的原文，不换算、不推测
- 标题日期用抓取时间（`fetched_at`）换算到用户时区（默认 Asia/Shanghai）的日期
- 不写「数据采集时间/来源说明」这类后记；只在 `errors` 非空时补一行
  「未取到：<源名>（<原因>）」

完成判据：全球头条 ≥5 条、国内热点 ≥5 条，每条都带来源名，除标注
「该源未提供链接」的条目外都能点开对应 URL；同类事件已合并、没有占位条目，
也没有凭记忆补的旧闻。

## 源可用性（2026-12-23 本机复测）

可直连（`--check` 全部 ok，并发约 0.5s）：
- The Hear（20 国头版，免 key）
- 微博热搜、腾讯新闻、华尔街见闻、少数派、InfoQ 中文
- France 24

- 华尔街见闻的 `api-one.wallstcn.com` DNS 偶发失败：脚本已内置备用域
  `api-one-wscn.awtmt.com` 自动回退（2026-12-23 实测备用域正常）。

仍取不到（2026-12-23 复测连接失败，别反复重试）：
- BBC（含 BBC 中文）、The Guardian、Al Jazeera、Reuters（经 Google News 中转）
- V2EX、36kr、GitHub Trending、HuggingFace

脚本对每个源独立捕获异常：单源失败只写进 `errors`，其余照常返回。
偶发超时（`TimeoutError` / `URLError`）脚本自动重试 1 次；仍失败就按上面的格式
在简报末尾说明缺失，**不用旧闻或搜索结果顶替**。

## 常见问题

| 症状 | 处理 |
| --- | --- |
| 大面积 `errors` | 先 `--check` 看是全网抖动还是个别源；确认网络问题后如实告知只拿到部分 |
| `wallstreetcn` DNS 失败 | 脚本已自动切备用域；仍失败就按 errors 说明缺失 |
| RSS 源 0 items | 可能 `--hours` 太紧，试 `--hours 0`（或 72）重跑；先看该源今日有没有更新 |
| `ai_overview` 与头条冲突 | 以头条原文为准，概述只当线索 |
| 想查某天历史新闻 | 脚本只抓当下，无历史检索；直接说明 |
| `--sources cn` 仍想带全球头条 | 显式写 `--sources hear,cn` 或默认不写 `--sources` |

## 环境注意

- 零依赖：任意 `python3`（≥3.8）可跑，不需要 venv、不需要 requests
- 需要 Python 处理时写成 `.py` 文件再跑；`python3 -c` 这类内联脚本在 cron /
  安全扫描下会被直接拦掉
- 脚本只读公开接口：不写文件、不改系统状态
