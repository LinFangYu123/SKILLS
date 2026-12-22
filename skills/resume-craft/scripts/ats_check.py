#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ats_check.py — 简历 ATS 机检（完整性 / 结构 / 人称 / 日期 / 量化 / 关键词）

可机检的部分自动查，人工目视项（多栏、字体、页眉页脚等）仍按
references/ats-checklist.md 过一遍。关键词由 Phase 1 的 JD 分析得到，
通过 --keywords / --keywords-file 传入（脚本不替你从 JD 抽词）。

用法:
  python3 scripts/ats_check.py resume.pdf --keywords "Python, SQL, Docker" --years 3
  python3 scripts/ats_check.py resume.pdf --keywords-file kw.txt --out ats-report.md
  python3 scripts/ats_check.py resume.html --keywords "必需:Python,加分:Kubernetes"

关键词文件每行一个：`Python`（默认必需）、`必需:SQL`、`加分:Docker`；
`#` 开头为注释。

退出码: 0 无 fail; 1 有 fail（提取文本过少 / 缺邮箱 / 关键词分 < --min-score 等）。
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path

SECTION_PATTERNS = {
    "工作/实习经历": r"(工作经历|工作经验|实习经历|Work\s*Experience|Professional\s*Experience|Employment|Experience)",
    "项目经历": r"(项目经历|项目经验|Projects?|Project\s*Experience)",
    "教育经历": r"(教育经历|教育背景|Education)",
    "专业技能": r"(专业技能|技能清单|技术栈|个人技能|Skills|Technical\s*Skills)",
    "求职意向/摘要": r"(求职意向|个人简介|个人优势|专业摘要|Summary|Profile)",
}


def die(msg, code=1):
    sys.stderr.write(f"[error] {msg}\n")
    sys.exit(code)


def run(cmd, timeout=60):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "section", "article"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag in ("p", "div", "li", "h1", "h2", "h3", "h4", "tr", "section"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_text(raw: str) -> str:
    raw = re.sub(r"<li\b[^>]*>", "\n• ", raw, flags=re.I)
    p = _TextParser()
    p.feed(raw)
    text = "".join(p.parts)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def docx_text_and_media(path: Path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
            media = [n for n in z.namelist() if n.startswith("word/media/")]
    except Exception as e:
        die(f"读取 DOCX 失败: {e}")
    xml = xml.replace("</w:p>", "\n")
    text = re.sub(r"<[^>]+>", "", xml)
    text = re.sub(r"[ \t]+", " ", text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln), media


def extract(path: Path):
    """返回 (text, pages|None, fmt, raw_html|None, extra_info dict)"""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        for tool in ("pdftotext", "pdfinfo"):
            if not shutil.which(tool):
                die(f"缺少 {tool}（处理 PDF 需要 poppler-utils）")
        r = run(["pdftotext", "-layout", str(path), "-"])
        if r is None or r.returncode != 0:
            die(f"pdftotext 失败: {path}")
        text = r.stdout or ""
        pages = None
        r2 = run(["pdfinfo", str(path)])
        for line in (r2.stdout if r2 else "").splitlines():
            if line.startswith("Pages:"):
                try:
                    pages = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
        return text, pages, "pdf", None, {}
    if suffix in (".html", ".htm"):
        raw = path.read_text(encoding="utf-8", errors="replace")
        return html_text(raw), None, "html", raw, {}
    if suffix == ".docx":
        text, media = docx_text_and_media(path)
        return text, None, "docx", None, {"media": media}
    if suffix in (".md", ".markdown", ".txt"):
        text = path.read_text(encoding="utf-8", errors="replace")
        return text, None, suffix.lstrip("."), None, {}
    die(f"不支持的格式: {suffix}（支持 .pdf/.html/.docx/.md/.txt）")


def add(items, group, name, status, detail=""):
    items.append({"group": group, "name": name, "status": status, "detail": detail})


def parse_keywords(args):
    raw = []
    if args.keywords:
        raw.extend(re.split(r"[,，、\n]", args.keywords))
    if args.keywords_file:
        p = Path(args.keywords_file)
        if not p.exists():
            die(f"关键词文件不存在: {p}")
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            raw.append(s)
    out, seen = [], set()
    for item in raw:
        s = item.strip()
        if not s:
            continue
        level = "必需"
        m = re.match(r"^(必需|必须|required|must)\s*[:：]\s*(.+)$", s, re.I)
        if m:
            kw = m.group(2).strip()
        else:
            m = re.match(r"^(加分|优先|plus|preferred)\s*[:：]\s*(.+)$", s, re.I)
            if m:
                level, kw = "加分", m.group(2).strip()
            else:
                kw = s
        if not kw or kw.lower() in seen:
            continue
        seen.add(kw.lower())
        out.append({"kw": kw, "level": level})
    return out


def count_kw(text: str, text_lower: str, kw: str) -> int:
    k = kw.strip()
    if re.fullmatch(r"[A-Za-z0-9_+#.\- ]+", k):
        pat = r"(?<![A-Za-z0-9_])" + re.escape(k) + r"(?![A-Za-z0-9_])"
        return len(re.findall(pat, text, re.I))
    return text_lower.count(k.lower())


def main():
    ap = argparse.ArgumentParser(description="简历 ATS 机检")
    ap.add_argument("resume", help="简历文件（.pdf/.html/.docx/.md/.txt）")
    ap.add_argument("--keywords", help="关键词，逗号分隔（可用 必需:/加分: 前缀）")
    ap.add_argument("--keywords-file", help="关键词文件（每行一个，支持 必需:/加分: 前缀）")
    ap.add_argument("--years", type=float, default=None, help="工作年限：用于对照页数规则（0~5→1 页，5~15→1~2 页，15+→2 页最多 3）")
    ap.add_argument("--min-score", type=float, default=80.0, help="关键词命中率阈值（默认 80）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--out", help="把报告写入 Markdown 文件")
    args = ap.parse_args()

    path = Path(args.resume)
    if not path.exists():
        die(f"简历不存在: {path}")
    text, pages, fmt, raw_html, extra = extract(path)
    text_lower = text.lower()
    items = []

    # ---------- 提取与页数 ----------
    chars = len(re.sub(r"\s", "", text))
    if chars < 200:
        add(items, "提取与页数", "可提取文本量", "fail",
            f"仅 {chars} 字符（<200）：可能扫描版/图片型 / 排版遮挡 / 空白页，重新导出文本型 PDF")
    else:
        add(items, "提取与页数", "可提取文本量", "ok", f"{chars} 字符")
    if pages is not None:
        if args.years is None:
            add(items, "提取与页数", "页数", "ok", f"{pages} 页（未给 --years，跳过年限规则）")
        else:
            y = args.years
            max_pages = 1 if y <= 5 else (2 if y <= 15 else 3)
            if pages <= max_pages:
                add(items, "提取与页数", "页数", "ok", f"{pages} 页（{y:g} 年经验，上限 {max_pages} 页）")
            else:
                add(items, "提取与页数", "页数", "warn",
                    f"{pages} 页超过 {y:g} 年经验建议上限 {max_pages} 页——删低信息模块/压缩旧经历")
    else:
        add(items, "提取与页数", "页数", "ok", f"{fmt} 无固定页数（PDF 导出后再核对）")

    # ---------- 格式 / 结构 ----------
    if fmt == "html" and raw_html is not None:
        for label, pat, why in (
            ("<table> 标签", r"<table\b", "表格会打乱 ATS 解析顺序，改单列 div"),
            ("<img> 标签", r"<img\b", "图片里的文字进不了解析器"),
            ("多栏 CSS", r"column-count\s*:|\bcolumns\s*:", "多栏排版解析顺序会乱，改单列"),
            ("<header>/<footer>", r"<(?:header|footer)\b", "关键信息不要放页眉页脚"),
        ):
            hits = re.findall(pat, raw_html, re.I)
            if hits:
                add(items, "格式结构", label, "warn", f"检测到 {len(hits)} 处——{why}")
            else:
                add(items, "格式结构", label, "ok", "未检测到")
    elif fmt == "docx":
        media = extra.get("media") or []
        if media:
            add(items, "格式结构", "内嵌图片", "warn", f"检测到 {len(media)} 张图片/图标；文字信息不要放图片里")
        else:
            add(items, "格式结构", "内嵌图片", "ok", "未检测到")
        add(items, "格式结构", "DOCX 项目符号", "ok", "列表符号可能非文本提取，交付前用 pdftotext 或改 PDF 核对")
    else:
        add(items, "格式结构", "版面结构", "ok", "需按 ats-checklist.md 目视核对：单栏/无表格/无页眉页脚/标准字体")

    # 联系信息
    email = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    add(items, "内容规范", "邮箱", "ok" if email else "fail",
        email.group(0) if email else "未找到邮箱（ATS 与 HR 都必需）")
    phone = re.search(r"(?<!\d)(?:\+?86[\s-]?)?1[3-9]\d{9}(?!\d)", text) or \
        re.search(r"(?<!\d)\+?\d[\d\s\-()]{8,15}\d(?!\d)", text)
    add(items, "内容规范", "电话", "ok" if phone else "warn",
        (phone.group(0).strip() if phone else "未找到电话（常见必需项）"))
    for label, pat in (("GitHub", r"github\.com/|github\.io"), ("LinkedIn", r"linkedin\.com/")):
        if re.search(pat, text, re.I):
            add(items, "内容规范", label, "ok", "已包含链接")
    # 敏感信息
    sensitive = []
    if re.search(r"\b\d{17}[\dXx]\b", text):
        sensitive.append("疑似身份证号——建议删除，ATS 不需要且泄露风险高")
    if re.search(r"(出生年月|出生日期|婚姻状况|政治面貌)", text):
        sensitive.append("出现出生日期/婚姻状况/政治面貌等字段，无益筛选且有歧视风险，建议删")
    if sensitive:
        add(items, "内容规范", "敏感信息", "warn", "；".join(sensitive))
    # 人称
    en_pron = re.findall(r"\b(?:I|me|my|we|our|ours|he|she|his|her)\b", text, re.I)
    cn_wo = text.count("我") - len(re.findall("自我", text))
    if en_pron or cn_wo > 0:
        add(items, "内容规范", "第一/第三人称", "warn",
            f"检测到英文代词 {len(en_pron)} 处、中文「我」{cn_wo} 处；简历用无主语动词开头")
    else:
        add(items, "内容规范", "第一/第三人称", "ok", "未检测到")

    # 标准段落标题
    for name, pat in SECTION_PATTERNS.items():
        found = re.search(pat, text, re.I)
        if found:
            add(items, "标准段落标题", name, "ok", f"命中「{found.group(0)}」")
        else:
            required = name in ("工作/实习经历", "项目经历", "教育经历", "专业技能")
            if name == "工作/实习经历":
                # 项目经历可部分替代经历段
                alt = re.search(SECTION_PATTERNS["项目经历"], text, re.I)
                add(items, "标准段落标题", name, "ok" if alt else "warn",
                    "未检出标准标题，仅有项目段" if alt else "未检出工作经历/实习经历标题")
            else:
                add(items, "标准段落标题", name, "warn" if required else "ok",
                    "未检出标准标题（ATS 靠标题识别段落；用中英文标准写法）" if required else "未检出（可选）")

    # 日期格式一致性
    styles = {
        "YYYY.MM": len(re.findall(r"\b\d{4}\.\d{1,2}\b", text)),
        "YYYY-MM": len(re.findall(r"\b\d{4}-\d{1,2}\b", text)),
        "YYYY年M月": len(re.findall(r"\d{4}年\d{1,2}月", text)),
        "MM/YYYY": len(re.findall(r"\b\d{1,2}/\d{4}\b", text)),
    }
    used = {k: v for k, v in styles.items() if v}
    if len(used) > 1:
        add(items, "内容规范", "日期格式", "warn",
            "混用多种：" + "、".join(f"{k}×{v}" for k, v in used.items()) + " → 全文统一成一种")
    elif used:
        add(items, "内容规范", "日期格式", "ok", next(iter(used)))
    else:
        add(items, "内容规范", "日期格式", "warn", "未识别到日期（检查格式如 2021.06）")

    # bullet 与量化密度
    bullets = [ln for ln in text.splitlines() if re.match(r"^\s*[•·●▪◦\-*–—]\s+", ln)]
    bullet_note = ""
    if not bullets and fmt == "pdf":
        # Chromium 打印的默认列表符（list-style）不进文本层：按行首缩进启发式推测
        bullets = [ln for ln in text.splitlines()
                   if re.match(r"^\s+\S", ln) and len(ln.strip()) >= 15]
        if bullets:
            bullet_note = "（PDF 未提取到 • 字符，按缩进推测；建议 HTML 手动写 • 或 CSS li::before{content:'• '}）"
    if not bullets:
        add(items, "量化", "项目符号列表", "warn", "未识别到 bullet 行（•/-）；确认不是整段文字")
    else:
        if bullet_note:
            add(items, "量化", "项目符号列表", "warn", f"{len(bullets)} 条{bullet_note}")
        else:
            add(items, "量化", "项目符号列表", "ok", f"{len(bullets)} 条")
        with_digit = sum(1 for ln in bullets if re.search(r"\d", ln))
        ratio = with_digit / len(bullets)
        status = "ok" if ratio >= 0.5 else "warn"
        add(items, "量化", "bullet 含数字比例", status,
            f"{with_digit}/{len(bullets)}（{ratio:.0%}）" + ("" if status == "ok" else "——补规模/结果数字（用估算要经用户确认）"))

    # ---------- 关键词匹配 ----------
    kws = parse_keywords(args)
    kw_rows = []
    score_info = None
    if kws:
        for k in kws:
            cnt = count_kw(text, text_lower, k["kw"])
            kw_rows.append({"keyword": k["kw"], "level": k["level"], "count": cnt,
                            "hit": cnt > 0})
        total = len(kw_rows)
        hit = sum(1 for r in kw_rows if r["hit"])
        req = [r for r in kw_rows if r["level"] == "必需"]
        plus = [r for r in kw_rows if r["level"] == "加分"]
        total_score = hit / total * 100
        req_hit = sum(1 for r in req if r["hit"])
        req_score = (req_hit / len(req) * 100) if req else None
        plus_hit = sum(1 for r in plus if r["hit"])
        score_info = {
            "total": total, "hit": hit, "score": round(total_score, 1),
            "required_total": len(req), "required_hit": req_hit,
            "required_score": round(req_score, 1) if req_score is not None else None,
            "plus_total": len(plus), "plus_hit": plus_hit,
            "min_score": args.min_score,
        }
        # 强制阈值按 required_score（无必需项则按总分）
        eff = req_score if req_score is not None else total_score
        if eff < args.min_score:
            add(items, "关键词", "关键词命中率", "fail",
                f"{eff:.0f}% < 阈值 {args.min_score:.0f}%（必需 {req_hit}/{len(req)}，加分 {plus_hit}/{len(plus) if plus else 0}）"
                "——补真实命中或换更匹配的 JD，不硬塞")
        else:
            add(items, "关键词", "关键词命中率", "ok",
                f"{eff:.0f}%（必需 {req_hit}/{len(req)}，加分 {plus_hit}/{len(plus) if plus else 0}）")

    # ---------- 输出 ----------
    fails = [i for i in items if i["status"] == "fail"]
    warns = [i for i in items if i["status"] == "warn"]
    result = {
        "file": str(path), "format": fmt, "pages": pages, "chars": chars,
        "items": items, "keywords": kw_rows, "score": score_info,
        "summary": {"fail": len(fails), "warn": len(warns)},
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        lines = [f"# ATS 机检报告 — {path.name}", ""]
        lines.append(f"- 格式: {fmt} | 页数: {pages if pages is not None else 'N/A'} | 可提取文本: {chars} 字符")
        mark = {"ok": "✅", "warn": "⚠️", "fail": "❌"}
        order, grouped = [], {}
        for it in items:
            if it["group"] not in grouped:
                order.append(it["group"])
                grouped[it["group"]] = []
            grouped[it["group"]].append(it)
        for g in order:
            lines += ["", f"## {g}", ""]
            for it in grouped[g]:
                lines.append(f"- {mark[it['status']]} **{it['name']}**: {it['detail']}")
        if kw_rows:
            lines += ["", "## 关键词对照", "", "| 关键词 | 级别 | 命中次数 | 状态 |", "| --- | --- | --- | --- |"]
            for r in kw_rows:
                lines.append(f"| {r['keyword']} | {r['level']} | {r['count']} | "
                             f"{'✅' if r['hit'] else '❌ 缺失'} |")
            s = score_info
            lines += ["", f"总分: 必需 {s['required_hit']}/{s['required_total']}"
                      f"（{s['required_score'] if s['required_score'] is not None else 'N/A'}%）"
                      f" | 加分 {s['plus_hit']}/{s['plus_total']} | 阈值 {args.min_score:g}%"]
        lines += ["", f"**汇总**: ❌ {len(fails)} 项，⚠️ {len(warns)} 项"]
        report = "\n".join(lines) + "\n"
        print(report)
        if args.out:
            Path(args.out).write_text(report, encoding="utf-8")
            print(f"[out] 报告已写入 {args.out}")

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
