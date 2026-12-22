# SKILLS

个人 Agent Skills 集合仓库,兼容开放 Agent Skills 生态([agentskills.io](https://agentskills.io) 规范)。

每个子目录包含一个技能,以 `SKILL.md` 描述其名称与用途,可被 Claude Code、Codex、OpenCode、pi 等主流 AI 编程 agent 识别和加载。

## 目录结构

```
SKILLS/
├── README.md
└── skills/
    ├── find-skills/         # 技能发现助手:搜索、评估、安装与更新技能
    ├── content-summary/     # 文档/字幕/视频总结,自带提取/转写/拆帧脚本
    ├── code-analysis-docs/  # 代码分析→技术文档,自带输出模板
    ├── grill/               # 连环拷问打磨方案,文档按需生成
    ├── create-skill/        # 创建与打磨技能的元技能
    ├── code-review/         # 按语言细分的代码审查，台账沉淀已确认问题
    ├── teach/               # 教学工作室：跨会话带你学一个主题，自带讲义脚手架
    ├── resume-craft/        # 简历打磨：JD 定制+ATS 机检+PDF 管线，显式调用
    ├── global-hot-news/     # 全球热点速览：20 国头条 + 国内热搜，零依赖并发抓取
    └── explain-clearly/     # 讲到一次就懂：按听众背景选类比池，默认 C/C++03
```

## 技能列表

| 技能 | 说明 |
| --- | --- |
| [find-skills](skills/find-skills/) | 当你问"有没有能做 X 的 skill"时,自动搜索并评估开放的技能生态:中文触发、本地已装检查、先试后装(`use`)、来源/GitHub stars 核验,安装前须用户确认 |
| [content-summary](skills/content-summary/) | 文档与字幕总结:PDF(含扫描版 OCR 兜底)/DOCX/MD + SRT/VTT/ASS/LRC/JSON 字幕 + YouTube/B站链接(字幕优先;无字幕时口播/播客走本地 faster-whisper 转写,PPT/录屏走拆帧视觉兜底) + 对话粘贴转录;自带预检/清洗/转写/长文分块/引文校验/拆帧脚本,产出带时间戳和转写修正表的结构化摘要 |
| [code-analysis-docs](skills/code-analysis-docs/) | 代码分析输出技术文档:五阶段流程(侦察→架构深潜→质量评估→基建→成文),证据驱动、引用真实文件路径、置信度追踪,附架构报告/README/API 参考/ADR 产出模板 |
| [grill](skills/grill/) | 连环拷问打磨方案/设计:设计树建模 + 分轮追问(每轮给推荐答案),事实自己查、决策问用户;默认不产出文档,仅在明确要求时才写词汇表(CONTEXT.md)与 ADR |
| [create-skill](skills/create-skill/) | 创建与打磨技能的元技能:采集意图→起草 SKILL.md(frontmatter/openai.yaml/渐进式披露)→测试触发→迭代收尾,内置本仓库全部规范 |
| [code-review](skills/code-review/) | 按语言细分的代码审查:自动识别文件类型加载对应语言清单(Python/TS/Go/C-C++/Java/Rust/通用),可借助 ctags/joern 等代码图谱工具;经用户确认的问题写入持久台账并按模式合并去重,高频模式后续优先复查 |
| [teach](skills/teach/) | 教学工作室(显式调用):把当前目录当学习工作区,跨会话维护使命(MISSION)、学习路径与里程碑(PROGRESS)、概念级掌握度(mastery)、可交互 HTML 讲义(lessons)与阶段复盘;融合上游 teach 的工作区模型 + tutor 的零提示测验与熟练度追踪 + Cursor teaching 的里程碑/复盘;自带零依赖脚手架,开箱即得排版好的样式与自测组件 |
| [resume-craft](skills/resume-craft/) | 简历打磨(显式调用):以主简历为事实源,六阶段流程(素材盘点→JD 分级匹配评分+红旗识别→定制决策/场景微调→bullet 量化改写→ATS 机检+人检→HTML→PDF 产出),内置 X-Y-Z/STAR/CAR 量化框架与强动词/估算红线,自带 ats_check.py ATS 预检脚本与 html_to_pdf.py 渲染管线(chrome-headless-shell/weasyprint),含版本管理/投递台账/修改说明模板 |
| [global-hot-news](skills/global-hot-news/) | 全球热点速览：并发抓 The Hear 20 国头版头条(每国 12–39 家媒体,含中国)+ 国内热搜与主流媒体(微博/腾讯新闻/华尔街见闻/少数派/InfoQ)+ France 24,零依赖抓取脚本支持源健康检查(--check)/时效过滤(--hours)/自动重试与华尔街见闻备用域,产出带来源链接与今日焦点的中文纯文本简报,同一事件并列各国报道框架 |
| [explain-clearly](skills/explain-clearly/) | 把复杂概念/报错/术语/别人的文档讲到一次就懂(默认自动触发):结论先行,四步骨架「最小完整答案→类比→机制→对你的影响」;类比按听众背景从 4 个池子取(C/C++03 默认、Web/JS、托管语言、非技术),每个类比标注失效边界;覆盖 6 个任务分支(概念机制/报错堆栈/代码设计/术语缩写/别人的文档/数学金融算法) |

## 安装方式

### pi

```bash
pi install git:github.com/LinFangYu123/SKILLS
```

### Claude Code / Codex / Cursor 等(通过 skills CLI)

```bash
npx skills add LinFangYu123/SKILLS
```

### 手动安装

把 `skills/<技能名>/` 复制(或 symlink)到对应 agent 的技能目录,例如:

```bash
# pi 全局技能目录
cp -r skills/find-skills ~/.pi/agent/skills/

# Claude Code
cp -r skills/find-skills ~/.claude/skills/
```


