#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""preflight.py — content-summary 环境自检

在下载/转写/拆帧前跑一遍：确认工具链、faster-whisper 模型缓存、浏览器 cookie、
硬件情况；可选附加 --url 查视频元数据与字幕轨（识别登录墙/仅弹幕）。

用法:
  python3 scripts/preflight.py                  # 本地环境体检
  python3 scripts/preflight.py --json           # JSON 输出（机器可读）
  python3 scripts/preflight.py --url <视频链接>  # 附加: 元数据 + 字幕轨分类
  python3 scripts/preflight.py --network        # 附加: hf-mirror 连通性

退出码: 0 可继续; 1 缺核心工具（yt-dlp / ffmpeg / ffprobe）。
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

CORE = {"yt-dlp", "ffmpeg", "ffprobe"}


def which(name):
    return shutil.which(name)


def run(cmd, timeout=20):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None


def first_line(cmd):
    r = run(cmd)
    if not r:
        return None
    out = (r.stdout or "") + "\n" + (r.stderr or "")
    for line in out.splitlines():
        line = line.strip()
        if line:
            return line[:160]
    return None


def add(items, group, name, status, detail):
    items.append({"group": group, "name": name, "status": status, "detail": detail})


def cache_size(path: Path) -> int:
    seen, total = set(), 0
    for f in path.rglob("*"):
        try:
            if f.is_file():
                st = f.stat()
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
                total += st.st_size
        except OSError:
            pass
    return total


def hub_cache_dir() -> Path:
    env = (os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE"))
    if env:
        return Path(env)
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def check_tools(items):
    ver = first_line(["yt-dlp", "--version"]) if which("yt-dlp") else None
    add(items, "基础工具", "yt-dlp",
        "ok" if ver else "missing",
        ver or "未安装（视频链接下载与字幕抽取必需）")

    for tool in ("ffmpeg", "ffprobe"):
        if which(tool):
            v = first_line([tool, "-version"])
            add(items, "基础工具", tool, "ok", (v or "已安装")[:100])
        else:
            add(items, "基础工具", tool, "missing", "未安装（转码/抽帧/静音检测必需）")

    add(items, "基础工具", "python3", "ok", platform.python_version())

    if which("BBDown"):
        add(items, "基础工具", "BBDown", "ok",
            first_line(["BBDown", "--version"]) or "已安装")
    else:
        add(items, "基础工具", "BBDown", "warn",
            "未安装：B站登录态字幕可改用 yt-dlp --cookies-from-browser / --cookies")

    for tool, hint in (
        ("pdftotext", "PDF 文本提取"),
        ("pdftoppm", "PDF 无文本层时转图片（多模态 OCR 兜底）"),
        ("libreoffice", "DOCX 转换（缺失时改用 read_file 直读）"),
        ("tesseract", "OCR 引擎（缺失时走 pdftoppm→read_file 看图 OCR）"),
    ):
        if which(tool):
            add(items, "文档工具", tool, "ok", hint)
        else:
            add(items, "文档工具", tool, "warn", f"未安装：{hint}")


def check_transcribe(items):
    # faster-whisper
    v = None
    try:
        import faster_whisper
        v = getattr(faster_whisper, "__version__", None) or "已安装"
    except Exception:
        pass
    if v:
        add(items, "转写", "faster-whisper", "ok", f"版本 {v}")
    else:
        add(items, "转写", "faster-whisper", "warn",
            "未安装：无字幕视频只能走拆帧路径")

    endpoint = os.environ.get("HF_ENDPOINT") or "(未设置，脚本默认 https://hf-mirror.com)"
    add(items, "转写", "HF_ENDPOINT", "ok", endpoint)

    hub = hub_cache_dir()
    model_dirs = [d for d in sorted(hub.glob("models--*")) if "whisper" in d.name.lower()]
    if not model_dirs:
        add(items, "转写", "whisper 模型缓存", "warn",
            f"{hub} 下无 whisper 模型：首次转写将从 hf-mirror 下载权重"
            "（tiny≈75MB / small≈484MB / medium≈1.5GB）")
    else:
        for d in model_dirs:
            name = d.name.replace("models--", "").replace("--", "/")
            weights = [f for f in d.rglob("model.bin") if f.is_file()]
            if weights:
                mb = max(w.stat().st_size for w in weights) / 1e6
                add(items, "转写", f"模型 {name}", "ok",
                    f"权重已就绪（model.bin {mb:.0f} MB，缓存总计 {cache_size(d) / 1e6:.0f} MB）")
            else:
                add(items, "转写", f"模型 {name}", "warn",
                    f"仅配置无权重（缓存 {cache_size(d) / 1e6:.1f} MB）：首次运行会下载")
    return hub


def check_hardware(items):
    cpus = os.cpu_count() or 1
    add(items, "硬件", "CPU", "ok", f"{cpus} 核")
    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, rest = line.partition(":")
            parts = rest.strip().split()
            if parts:
                mem[k] = int(parts[0]) / 1024.0  # KiB -> MiB
        add(items, "硬件", "内存", "ok",
            f"总 {mem.get('MemTotal', 0) / 1024:.1f} GiB，可用 {mem.get('MemAvailable', 0) / 1024:.1f} GiB")
    except Exception:
        add(items, "硬件", "内存", "warn", "读取 /proc/meminfo 失败")
    if which("nvidia-smi"):
        r = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])
        add(items, "硬件", "GPU", "ok",
            (r.stdout or "").strip().replace("\n", "; ") if r and r.returncode == 0 else "nvidia-smi 存在但查询失败")
    else:
        add(items, "硬件", "GPU", "warn", "无 GPU：faster-whisper 走 CPU，长音频转写较慢")


def check_cookies(items):
    candidates = [
        ("Firefox", [Path.home() / ".mozilla/firefox",
                     Path.home() / "snap/firefox/common/.mozilla/firefox",
                     Path.home() / ".var/app/org.mozilla.firefox/.mozilla/firefox"]),
        ("Chrome", [Path.home() / ".config/google-chrome"]),
        ("Chromium", [Path.home() / ".config/chromium"]),
        ("Brave", [Path.home() / ".config/BraveSoftware"]),
        ("Edge", [Path.home() / ".config/microsoft-edge"]),
    ]
    found, missing = [], []
    for name, paths in candidates:
        hit = [str(p) for p in paths if p.exists()]
        if hit:
            found.append(f"{name}: {hit[0]}")
        else:
            missing.append(name)
    if found:
        add(items, "浏览器 Cookie", "可用 profile", "ok", "; ".join(found))
    else:
        add(items, "浏览器 Cookie", "可用 profile", "warn",
            "未发现浏览器 profile：yt-dlp --cookies-from-browser 不可用，"
            "B站登录态字幕需用户提供 cookies 或改走音频转写")


def check_network(items):
    import urllib.request
    url = "https://hf-mirror.com/"
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=8) as resp:
            status = resp.status
        add(items, "网络", "hf-mirror.com", "ok" if status < 400 else "warn",
            f"HTTP {status}")
    except Exception as e:
        add(items, "网络", "hf-mirror.com", "warn", f"访问失败: {e}")


def check_url(items, url):
    if not which("yt-dlp"):
        add(items, "URL", "视频元数据", "missing", "yt-dlp 未安装")
        return
    meta_cmd = ["yt-dlp", "--skip-download", "--no-warnings", "--print",
                "%(title)s | %(uploader)s | %(duration_string)s | %(upload_date)s", url]
    r = run(meta_cmd, timeout=120)
    meta = (r.stdout or "").strip().splitlines()
    if meta and meta[0].strip():
        add(items, "URL", "视频元数据", "ok", meta[0].strip())
    else:
        add(items, "URL", "视频元数据", "warn",
            f"取元数据失败: {(r.stderr or '').strip()[-200:] if r else 'yt-dlp 无法执行'}")

    r = run(["yt-dlp", "--list-subs", url], timeout=120)
    raw = ((r.stdout or "") + "\n" + (r.stderr or "")) if r else ""
    login_wall = "only available when logged in" in raw.lower()

    section = "manual"
    manual, auto, danmaku = [], [], []
    for line in raw.splitlines():
        low = line.lower()
        if "available subtitles" in low:
            section = "manual"
            continue
        if "available automatic captions" in low:
            section = "auto"
            continue
        s = line.strip()
        if not s or s.startswith("[") or s.lower().startswith("language"):
            continue
        parts = s.split()
        if len(parts) < 2:
            continue
        lang = parts[0]
        if not re.match(r"^[A-Za-z0-9_.\-*]+$", lang):
            continue
        if lang.lower() == "danmaku":
            danmaku.append(lang)
        elif "auto" in lang.lower() or section == "auto":
            auto.append(lang)
        else:
            manual.append(lang)

    if manual:
        add(items, "URL", "字幕轨", "ok",
            f"手动字幕: {', '.join(manual[:12])}")
    elif auto:
        add(items, "URL", "字幕轨", "ok",
            f"仅 AI 自动字幕: {', '.join(auto[:12])}（拿到后加 --dedupe 清洗）")
    elif danmaku or login_wall:
        detail = "仅 danmaku（弹幕，不是字幕）" if danmaku else "无字幕信息"
        if login_wall:
            detail += "；yt-dlp 提示字幕需登录（登录墙）"
        detail += " → 方案: 提供 cookie / --cookies-from-browser / BBDown login / 音频转写兜底"
        add(items, "URL", "字幕轨", "warn", detail)
    else:
        add(items, "URL", "字幕轨", "warn", "未发现任何字幕轨 → 需音频转写或拆帧兜底")


def main():
    ap = argparse.ArgumentParser(description="content-summary 环境自检")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--url", help="附加检查该视频链接的元数据与字幕轨")
    ap.add_argument("--network", action="store_true", help="附加检查 hf-mirror 连通性")
    args = ap.parse_args()

    items = []
    if args.url:
        check_url(items, args.url)
    check_hardware(items)
    check_tools(items)
    check_transcribe(items)
    check_cookies(items)
    if args.network:
        check_network(items)

    if args.json:
        print(json.dumps({"items": items,
                          "can_proceed": not any(i["status"] == "missing" and i["name"] in CORE
                                                 for i in items)},
                         ensure_ascii=False, indent=2))
    else:
        cur = None
        for i in items:
            if i["group"] != cur:
                cur = i["group"]
                print(f"\n== {cur} ==")
            mark = {"ok": "[ok]  ", "warn": "[warn]", "missing": "[miss]"}[i["status"]]
            print(f"  {mark} {i['name']}: {i['detail']}")
        missing_core = [i["name"] for i in items
                        if i["status"] == "missing" and i["name"] in CORE]
        print()
        if missing_core:
            print(f"结论: 缺核心工具 {', '.join(missing_core)}，先安装再继续")
        else:
            print("结论: 核心工具齐全，可继续（[warn] 项见上，按需选择兜底路径）")

    bad = any(i["status"] == "missing" and i["name"] in CORE for i in items)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
