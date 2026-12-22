#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""html_to_pdf.py — 简历 HTML → PDF（自动挑选本机可用引擎并回读校验）

引擎优先级（auto）:
  1. chrome-headless-shell（Playwright 缓存，零 Python 依赖；本机实测中文/A4 正常）
  2. 系统 chromium / chrome
  3. weasyprint（Python 包或 CLI）
  4. libreoffice / soffice（最后兜底；HTML 导入可能产生幽灵空行，必须目视检查）

用法:
  python3 scripts/html_to_pdf.py resume.html -o resume.pdf
  python3 scripts/html_to_pdf.py resume.html -o resume.pdf --engine chromium

退出码: 0 成功且回读有文本; 1 渲染失败; 2 PDF 生成但文本提取异常（需人工检查）。
"""
import argparse
import glob
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def die(msg, code=1):
    sys.stderr.write(f"[error] {msg}\n")
    sys.exit(code)


def find_chrome_headless_shell():
    p = shutil.which("chrome-headless-shell")
    if p:
        return p
    pats = [
        str(Path.home() / ".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"),
        str(Path.home() / ".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac*/chrome-headless-shell"),
    ]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def find_chrome():
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        p = shutil.which(name)
        if p:
            return p
    for pat in (
        str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux*/chrome"),
        str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
    ):
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def find_weasyprint():
    if shutil.which("weasyprint"):
        return shutil.which("weasyprint")
    if importlib.util.find_spec("weasyprint"):
        return "python-weasyprint"
    return None


def find_libreoffice():
    for name in ("libreoffice", "soffice"):
        p = shutil.which(name)
        if p:
            return p
    return None


def pick_engine(preferred=None):
    engines = []
    if find_chrome_headless_shell():
        engines.append(("chrome-headless-shell", find_chrome_headless_shell()))
    if find_chrome():
        engines.append(("chromium", find_chrome()))
    if find_weasyprint():
        engines.append(("weasyprint", find_weasyprint()))
    if find_libreoffice():
        engines.append(("libreoffice", find_libreoffice()))
    if not engines:
        die("未找到可用 HTML→PDF 引擎（需要 chrome-headless-shell / chromium / weasyprint / libreoffice）")
    if preferred:
        for name, path in engines:
            if name == preferred:
                return name, path
        if preferred == "chromium" and find_chrome():
            return "chromium", find_chrome()
        die(f"指定引擎不可用: {preferred}；可用: {', '.join(n for n, _ in engines)}")
    return engines[0]


def run(cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def convert(engine, binpath, html: Path, out: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    uri = html.resolve().as_uri()

    if engine in ("chrome-headless-shell", "chromium"):
        # 完整 chrome 用临时 user-data-dir 避免撞已有 profile；headless-shell 不需要但不碍事
        with tempfile.TemporaryDirectory(prefix="resume-chrome-") as profile:
            cmd = [binpath, "--headless", "--disable-gpu", "--no-sandbox",
                   f"--user-data-dir={profile}", "--no-pdf-header-footer",
                   f"--print-to-pdf={out.resolve()}", uri]
            try:
                r = run(cmd, timeout=120)
            except subprocess.TimeoutExpired:
                die(f"{engine} 渲染超时")
        if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            die(f"{engine} 渲染失败 (exit {r.returncode}):\n{(r.stderr or r.stdout or '').strip()[-400:]}")

    elif engine == "weasyprint":
        if binpath == "python-weasyprint":
            from weasyprint import HTML  # type: ignore
            HTML(filename=str(html)).write_pdf(str(out))
        else:
            r = run([binpath, str(html), str(out)], timeout=120)
            if r.returncode != 0 or not out.exists():
                die(f"weasyprint 渲染失败:\n{(r.stderr or '').strip()[-400:]}")

    elif engine == "libreoffice":
        with tempfile.TemporaryDirectory(prefix="resume-lo-") as tmp:
            r = run([binpath, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(html)], timeout=180)
            produced = Path(tmp) / (html.stem + ".pdf")
            if r.returncode != 0 or not produced.exists():
                die(f"libreoffice 渲染失败:\n{(r.stderr or '').strip()[-400:]}")
            shutil.copyfile(produced, out)
        sys.stderr.write("[warn] libreoffice HTML 导入可能插入幽灵空段/改变间距，必须逐页目视检查\n")


def verify(pdf: Path):
    pages = None
    chars = None
    if shutil.which("pdfinfo"):
        r = run(["pdfinfo", str(pdf)], timeout=30)
        for line in (r.stdout or "").splitlines():
            if line.startswith("Pages:"):
                try:
                    pages = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
    if shutil.which("pdftotext"):
        r = run(["pdftotext", "-layout", str(pdf), "-"], timeout=60)
        txt = (r.stdout or "").strip()
        chars = len(txt)
        if r.returncode == 0 and txt:
            first = next((ln.strip() for ln in txt.splitlines() if ln.strip()), "")
        else:
            first = ""
    else:
        first = ""
        chars = -1
    return pages, chars, first


def main():
    ap = argparse.ArgumentParser(description="简历 HTML→PDF 渲染（自动挑引擎 + 回读校验）")
    ap.add_argument("html", help="HTML 文件路径")
    ap.add_argument("-o", "--output", help="输出 PDF（默认与 HTML 同名 .pdf）")
    ap.add_argument("--engine", choices=["auto", "chromium", "chrome-headless-shell", "weasyprint", "libreoffice"],
                    default="auto", help="渲染引擎（默认 auto）")
    args = ap.parse_args()

    html = Path(args.html)
    if not html.exists():
        die(f"HTML 不存在: {html}")
    out = Path(args.output) if args.output else html.with_suffix(".pdf")

    t0 = time.time()
    engine, binpath = pick_engine(None if args.engine == "auto" else args.engine)
    convert(engine, binpath, html, out)
    elapsed = time.time() - t0
    print(f"[ok] 渲染引擎={engine}  用时 {elapsed:.1f}s  -> {out}")

    pages, chars, first = verify(out)
    page_s = f"{pages} 页" if pages is not None else "页数未知(缺 pdfinfo)"
    if chars is not None and chars >= 0:
        print(f"[verify] {page_s}，可提取文本 {chars} 字符，首行: {first[:60]}")
    else:
        print(f"[verify] {page_s}（缺 pdftotext，跳过文本回读）")
    if chars is not None and 0 <= chars < 100:
        sys.stderr.write("[warn] 提取文本过少：检查是否空白页/图片化/字体渲染失败\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
