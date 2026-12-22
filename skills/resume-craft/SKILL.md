---
name: resume-craft
description: 显式调用的简历打磨技能 — 按目标岗位 JD 定制简历、ATS 兼容检查与关键词匹配评分、bullet 量化改写、排版与 PDF 产出。用户说"用 resume-craft""调用简历技能改简历""帮我做一版投 XX 岗位的简历"时使用。
version: "1.1.0"
disable-model-invocation: true
---

# Resume Craft（简历打磨）

以一份**主简历（master）为事实源**，针对目标岗位产出定制版简历。
核心原则：**定制 = 重排与强调真实经历，不是编造**。

## 何时使用

- 用户给出简历（PDF/DOCX/MD/HTML）+ 目标岗位 JD，要求"定制/匹配/投这个岗位"
- 要求"优化简历""改 bullet""加量化数据""ATS 检查/机器筛选过不过"
- 从零起草简历（先走素材盘点，素材不足时向用户追问）

## 不适用

- 只是想总结/朗读简历内容 → 用 content-summary
- 没有目标岗位的泛泛润色 → 仍可用本技能，跳过 JD 分析阶段，按技术岗通用结构改写

## 真伪红线（全程适用）

允许：重排真实信息、强调相关经历、把模糊表述写具体、使用 JD 中的标准术语。
禁止：添加没掌握的技能、篡改数字、虚构经历/头衔/证书。
估算数字（无精确值时）**必须经用户确认**并写成「约/≈/+ /区间」，不写假精确。拿不准是否属实时，问用户，不猜。

## 工作流程（六阶段，按序执行）

### Phase 0 · 素材盘点

1. 确认三类输入：①主简历或旧简历（PDF/HTML/MD/DOCX 均可；扫描版 PDF 用 `pdftoppm` 转图后 read_file 看图 OCR）②原始素材（项目文档、工作记录、代码仓库——比简历本身更完整）③目标岗位 JD（没有则记下跳过 Phase 1 的 JD 分析）
2. 素材比简历详细时，以素材为准重建事实清单：每段经历提取「做了什么 → 怎么做的 → 结果数字」
3. 检查点：能对每一条将写入简历的陈述指出事实来源（文件/用户确认），指不出就删或问

### Phase 1 · JD 分析与匹配评分

从 JD 提取三类关键词，并标注**级别（必需 / 加分）**：

- **硬技能**：语言、框架、工具、协议、证书
- **软技能**：JD 实际写出来的（leadership/跨团队协作……），不脑补
- **行业术语**：领域词汇（如网络方向：组播、高可用、转发平面）

同时记下硬条件（年限、学历、地点、薪资若给出）与 JD 红旗（仅提示、不替用户决策）：
「一人多岗」「抗压/弹性大」「高流动信号」「职责范围含糊」「薪资面议无区间」等；列 1~3 条给用户。

输出**关键词表**：`词 | 级别 | JD 出现次数 | 简历命中次数 | 落位建议`，并把关键词存成
`kw.txt`（每行一个，`必需:`/`加分:` 前缀）供 Phase 4 的 `ats_check.py` 使用。

评分规则：`必需匹配分 = 命中的必需关键词数 / JD 必需关键词总数 × 100`，目标 **≥80%**；
加分项单列统计，不拉低必需分。输出缺失关键词清单 + 近义不精确命中清单（如简历写"风险规避"而 JD 要"风险管理"）。

**完成判据**：关键词表列完、必需匹配分算出、红旗提示给出（如有）。

### Phase 2 · 定制决策

按收益从大到小排：

1. **求职意向/摘要**：镜像 JD 的岗位名与核心要求，含 5~8 个最重要关键词
2. **技能栏重排**：最匹配 JD 的技能放最前，补上真实掌握但漏写的缺失关键词
3. **经历调整**：最相关的 bullet 提到每段经历的第一条；关键词自然融入既有 bullet（核心词全文 2~4 次，不堆砌）
4. **取舍**：与目标岗位无关的模块（社团、无关项目）删掉让版面

场景微调（选相关条目用）：
- 技术岗投非技术公司：少堆术语，补业务结果（成本/效率/稳定性/收入）
- 大厂 → 创业：强调端到端 ownership、0→1、独立交付；创业 → 大厂：强调流程化、跨团队协作、规模化经验
- IC 兼管理：投管理岗把团队规模/交付放前；投 IC 岗技术深度放前，管理压一条
- 转行：可迁移技能 + 项目证据，教育/项目前移

检查点：定制后的必需匹配分 ≥80%，且每处修改都能通过真伪红线。

### Phase 3 · 起草与改写

- bullet 写作与量化方法（X-Y-Z、STAR、CAR、六类量化维度、估算方法与红线、弱→强改写）见
  [bullet-writing.md](./references/bullet-writing.md)——凡是要写或改 bullet 的分支都读它
- 技术岗结构（段落顺序、按人群/场景微调、技能分组、页数规则、GitHub 呈现）见
  [tech-structure.md](./references/tech-structure.md)——起草新简历或调整整体结构时读它
- 每条 bullet 的判据：动词开头 + 有具体数字/规模 + 体现结果而非职责。三者缺一即为未完成

### Phase 4 · ATS 检查（机检 + 人检）

1. **机检**（PDF 导出后，或对 HTML 先查）：
   ```bash
   python3 scripts/ats_check.py resume.pdf --keywords-file kw.txt --years 3 --out ats-report.md
   ```
   检查可提取文本量、页数对年限、邮箱/电话、标准段落标题、第一/三人称、日期一致性、
   bullet 量化比例、关键词命中率、HTML 禁用标签等；exit 1 = 有 fail。
2. **人检**：逐项过 [ats-checklist.md](./references/ats-checklist.md)（字体/页边距/单栏/页眉页脚/敏感信息等脚本查不到的项）
3. 输出结构化报告：格式问题、关键词命中对照表、修复后的预估匹配分。

判据：`ats_check.py` 无 fail；人检清单每项有结论；每个 ❌ 都有已落实的修复动作，并重新评分。

### Phase 5 · 产出与交付

1. 写 HTML 源（内联 CSS，中文字体 `Noto Sans CJK SC`，A4 margin，单栏）
   - bullet 用显式文本符号：`ul { list-style: none; } li::before { content: "• "; }`
     或每条 `<li>` 手写 `• `——Chromium 默认 list-style 圆点**不进 PDF 文本层**（实测 pdftotext 取不到）
2. HTML → PDF，用自带脚本（自动挑本机可用引擎）：
   ```bash
   python3 scripts/html_to_pdf.py resume.html -o resume.pdf
   ```
   引擎优先级：`chrome-headless-shell`（Playwright 缓存，本机实测中文/A4 正常）→ 系统
   `chromium/chrome` → `weasyprint`（若装了）→ `libreoffice` 最后兜底（HTML 导入会插幽灵空行，
   必须逐页目视）。脚本会 `pdfinfo`/`pdftotext` 回读确认页数与可提取文本。
3. 回读验证：脚本已查页数/文本量；再目视检查中文渲染、无溢出/空白页；`pdftotext -layout`
   抽查关键行是否乱码。
4. 版本管理/命名/投递台账/修改说明模板见
   [version-and-delivery.md](./references/version-and-delivery.md)——定稿或要交付修改说明时读它
5. 交付物：定制版 PDF + 同名 HTML 源 + ATS 报告 + 修改说明（含匹配分、关键词增删、Before/After、差距与面试话术）；
   不覆盖 master（只有用户确认的新事实才回写 master）。

检查点：PDF 可打开、中文正常、页数合规、文件名可追溯对应哪次投递。

## 产出物约定

定制过程同步产出一份**修改说明**（模板见 version-and-delivery.md），含关键词增删清单、before/after 对比、
匹配分、差距与面试话术，用户面试准备时可直接复用。

## 配套脚本（`scripts/`）

| 脚本 | 用途 |
| --- | --- |
| `ats_check.py` | ATS 机检：文本量/页数/联系方式/段标题/人称/日期/bullet 量化/关键词命中率；支持 `.pdf/.html/.docx/.md/.txt` |
| `html_to_pdf.py` | HTML→PDF：自动挑 chrome-headless-shell / chromium / weasyprint / libreoffice，并回读页数与文本 |

## 常见问题速查

| 症状 | 处理 |
| --- | --- |
| `import weasyprint` 失败 / 没有 weasyprint | 用 `scripts/html_to_pdf.py`（本机有 Playwright 缓存的 chrome-headless-shell） |
| PDF 中文乱码/空白页 | 确认 HTML `<meta charset="utf-8">` + `Noto Sans CJK SC` 字体；换引擎重导 |
| PDF 里 bullet 符号提取不到 | HTML 用显式文本 bullet（`li::before` 或手写 `• `），见 ats-checklist「PDF 文本层实操坑」 |
| `ats_check` 报可提取文本 <200 字符 | 疑似扫描/图片型 PDF：从 HTML 源重导，别投图片版 |
| 关键词分 <80% | 不硬塞：补真实命中，否则评估 JD 是否值得投；缺失项留给用户决定 |
| PDF 页数超 `--years` 上限 | 删低信息模块/压缩早期经历；确认 `--years` 填对 |
| libreoffice 导出有幽灵空行 | 换 `html_to_pdf.py` 的 chromium 管线；必须用 libreoffice 时逐页目视 |
