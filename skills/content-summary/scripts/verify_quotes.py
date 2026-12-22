#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_quotes.py — 摘要引文与时间戳可回查校验

输入摘要 + 清洗后的转写文本（SRT/VTT 或 subtitle_extract --format stamps），检查：
  1) 所有时间戳是否落在视频时长范围内；
  2) 带时间戳的原句引用（> "..."（mm:ss）或行内引号+时间）是否在该时间窗内找到；
  3) 无时间戳的引号内容是否在全文出现（未出现仅告警，可能为意译）；
  4) `frame_XXXX` 引用（可选 --frames-manifest）是否存在、时间是否与清单一致。

用法:
  python3 scripts/verify_quotes.py summary.md --transcript video.srt
  python3 scripts/verify_quotes.py summary.md --transcript video.stamps.txt \
      --frames-manifest frames/frames_manifest.tsv --window 20

退出码: 0 无失败; 1 存在失败项（引文没找到/时间戳越界/帧号不符）。
"""
import argparse
import difflib
import re
import sys
from pathlib import Path

# 时间戳：mm:ss 或 h:mm:ss（前后不能紧贴数字/冒号）
TS_RE = re.compile(r"(?<![\d:])(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?![\d:])")
# 字幕时间轴（SRT/VTT）
RANGE_RE = re.compile(
    r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?\s*-->\s*"
    r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")
STAMP_HEAD_RE = re.compile(r"^\[(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\]\s*(.*)$", re.S)
QUOTE_RE = re.compile(r"[“\"]([^”\"\n]{4,})[”\"]|「([^」\n]{4,})」")
FRAME_RE = re.compile(r"frame[_-]?(\d{1,4})", re.I)


def norm(s: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", s).lower()


def ts_sec(m) -> float:
    if m.group(1) is not None:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    # 当前 TS_RE 只有三组（h 可选），这里兼容两种分组
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def to_sec(h, m, s, ms=None) -> float:
    v = int(h or 0) * 3600 + int(m) * 60 + int(s)
    if ms:
        v += float("0." + ms)
    return v


def parse_transcript(path: Path):
    """返回 (entries, has_ts, full_text)。entries=[(start,end,text)]"""
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    if any("-->" in line for line in lines[:400]) or "-->" in text[:5000]:
        entries, cur = [], None
        for line in lines:
            m = RANGE_RE.match(line)
            if m:
                if cur and cur[2].strip():
                    entries.append((cur[0], cur[1], cur[2].strip()))
                cur = [to_sec(m.group(1), m.group(2), m.group(3), m.group(4)),
                       to_sec(m.group(5), m.group(6), m.group(7), m.group(8)), ""]
            elif cur is not None:
                s = line.strip()
                if not s or s.isdigit() or s.upper() == "WEBVTT":
                    continue
                cur[2] = (cur[2] + " " + s).strip()
        if cur and cur[2].strip():
            entries.append((cur[0], cur[1], cur[2].strip()))
        if entries:
            return entries, True, text

    # stamps 形态：空行分段，每段以 [mm:ss] 或 [h:mm:ss] 开头
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    entries = []
    for b in blocks:
        m = STAMP_HEAD_RE.match(b)
        if m:
            sec = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            body = m.group(4).strip()
        else:
            sec, body = None, b
        if body:
            entries.append([sec, None, body])
    if any(e[0] is not None for e in entries):
        for i in range(len(entries) - 1):
            if entries[i][0] is not None:
                entries[i][1] = entries[i + 1][0] if entries[i + 1][0] is not None else entries[i][0] + 10
        if entries and entries[-1][0] is not None and entries[-1][1] is None:
            entries[-1][1] = entries[-1][0] + 10
        out = [(e[0], e[1], e[2]) for e in entries if e[0] is not None]
        if out:
            return out, True, text

    return [], False, text


def longest_ratio(quote: str, hay: str) -> float:
    """引文归一化后与候选文本的最长公共子串覆盖比例。"""
    qn = norm(quote)
    if not qn:
        return 1.0
    hn = norm(hay)
    if qn in hn:
        return 1.0
    if not hn:
        return 0.0
    sm = difflib.SequenceMatcher(None, qn, hn, autojunk=False)
    m = sm.find_longest_match(0, len(qn), 0, len(hn))
    return m.size / len(qn)


def load_manifest(path: Path):
    """frames_manifest.tsv: frame\ttime\tmmss -> {frame_num: (sec, mmss)}"""
    out = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip() or line.startswith("frame\t"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        m = re.search(r"(\d+)", parts[0])
        if not m:
            continue
        out[int(m.group(1))] = (float(parts[1]), parts[2])
    return out


def main():
    ap = argparse.ArgumentParser(description="摘要引文与时间戳可回查校验")
    ap.add_argument("summary", help="摘要 Markdown 文件")
    ap.add_argument("--transcript", required=True,
                    help="转写文本（SRT/VTT 或 subtitle_extract --format stamps）")
    ap.add_argument("--frames-manifest", help="frames_manifest.tsv（校验 frame 引用）")
    ap.add_argument("--window", type=float, default=20.0,
                    help="引文时间窗 ± 秒（默认 20）")
    ap.add_argument("--threshold", type=float, default=0.6,
                    help="模糊匹配阈值 0~1（默认 0.6，容忍 ASR 错字）")
    args = ap.parse_args()

    summary_path, transcript_path = Path(args.summary), Path(args.transcript)
    for p in (summary_path, transcript_path):
        if not p.exists():
            sys.stderr.write(f"[error] 文件不存在: {p}\n")
            return 1

    entries, has_ts, full_text = parse_transcript(transcript_path)
    duration = max((e[1] for e in entries), default=0.0)
    if not has_ts:
        sys.stderr.write("[warn] transcript 无时间戳：退化为全文包含校验\n")

    manifest = load_manifest(Path(args.frames_manifest)) if args.frames_manifest else None

    fails, warns, checks = 0, 0, 0
    ts_checked = 0
    lines = summary_path.read_text(encoding="utf-8", errors="replace").splitlines()
    in_code = False
    for lineno, raw in enumerate(lines, 1):
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line:
            continue

        ts_matches = [(ts_sec(m), m.group(0)) for m in TS_RE.finditer(line)]
        for sec, raw_ts in ts_matches:
            ts_checked += 1
            if has_ts and sec > duration + 5:
                fails += 1
                print(f"[FAIL] L{lineno}: 时间戳 {raw_ts} 超出转写时长 "
                      f"{int(duration // 60):02d}:{int(duration % 60):02d}")
            elif has_ts and sec < 0:
                fails += 1
                print(f"[FAIL] L{lineno}: 非法时间戳 {raw_ts}")

        # 引文校验
        for qm in QUOTE_RE.finditer(line):
            quote = (qm.group(1) or qm.group(2) or "").strip()
            if len(norm(quote)) < 4:
                continue
            checks += 1
            if not has_ts:
                ok = norm(quote) in norm(full_text)
                if not ok:
                    warns += 1
                    print(f"[warn] L{lineno}: 引文未在全文精确命中: \"{quote[:30]}\"")
                continue
            if ts_matches:
                t0 = min(s[0] for s in ts_matches)
                t1 = max(s[0] for s in ts_matches)
                lo, hi = t0 - args.window, t1 + args.window
                hay = " ".join(e[2] for e in entries if e[0] <= hi and e[1] >= lo)
                ratio = longest_ratio(quote, hay)
                if ratio < args.threshold:
                    fails += 1
                    print(f"[FAIL] L{lineno}: 引文在 {t0:.0f}s 附近未找到 "
                          f"(最长一致 {ratio:.0%}): \"{quote[:40]}\"")
            else:
                ok = norm(quote) in norm(full_text)
                if not ok:
                    warns += 1
                    print(f"[warn] L{lineno}: 无时间戳引文未在全文精确命中: "
                          f"\"{quote[:40]}\"（核对是否意译/改写）")

        # frame 引用校验
        if manifest is not None:
            for fm in FRAME_RE.finditer(line):
                num = int(fm.group(1))
                if num not in manifest:
                    fails += 1
                    print(f"[FAIL] L{lineno}: frame_{num:04d} 不在 frames_manifest 中")
                    continue
                msec, mmmss = manifest[num]
                if ts_matches:
                    ok = any(abs(sec - msec) <= 2.0 for sec, _ in ts_matches)
                    if not ok:
                        fails += 1
                        print(f"[FAIL] L{lineno}: frame_{num:04d} 清单时间 {mmmss} "
                              f"与引用时间戳不一致")

    total_quote = checks
    print(f"\n总计: 时间戳 {ts_checked} 个 / 引文 {total_quote} 条 / "
          f"失败 {fails} / 警告 {warns}")
    if fails:
        print("结论: 存在失败项，回查原文并修正摘要后再交付。")
        return 1
    print("结论: 时间戳与引文校验通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
