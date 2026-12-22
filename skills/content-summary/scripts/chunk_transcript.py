#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chunk_transcript.py — 长转写文本按字符预算切块（保留时间戳）

输入：subtitle_extract.py --format stamps 产出的 `[mm:ss] 段落`（或纯文本）。
输出：chunk_001.txt ... + manifest.tsv，供逐块提炼要点后汇总。

用法:
  python3 scripts/chunk_transcript.py video.stamps.txt -o ./chunks --max-chars 12000
  python3 scripts/chunk_transcript.py video.stamps.txt -o ./chunks --max-chars 8000 --overlap 1

块间 overlap 默认 1 个段落（保留跨块上下文），设为 0 关闭。
"""
import argparse
import re
import sys
from pathlib import Path

STAMP_RE = re.compile(r"^\[(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\]\s*")
SENT_RE = re.compile(r"[^。！？!?；;.\n]+[。！？!?；;.]?|\n+")
ARROW_RE = re.compile(r"\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->")


def die(msg, code=1):
    sys.stderr.write(f"[error] {msg}\n")
    sys.exit(code)


def fmt_hms(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def stamp_seconds(prefix_match):
    h = int(prefix_match.group(1) or 0)
    m = int(prefix_match.group(2))
    s = int(prefix_match.group(3))
    return h * 3600 + m * 60 + s


def split_oversize(block: str, max_chars: int):
    """把超长段落按句子切成 <= max_chars 的小块；后续块继承首段的时间戳前缀。"""
    m = STAMP_RE.match(block)
    prefix = m.group(0) if m else ""
    body = block[len(prefix):] if prefix else block
    pieces, cur = [], ""
    for sent in SENT_RE.findall(body):
        if not sent:
            continue
        if len(cur) + len(sent) > max_chars and cur:
            pieces.append(cur)
            cur = ""
        if len(sent) > max_chars:  # 单句仍超长：硬切
            if cur:
                pieces.append(cur)
                cur = ""
            while len(sent) > max_chars:
                pieces.append(sent[:max_chars])
                sent = sent[max_chars:]
            cur = sent
        else:
            cur += sent
    if cur:
        pieces.append(cur)
    if not pieces:
        pieces = [body]
    return [prefix + pieces[0]] + pieces[1:]


def main():
    ap = argparse.ArgumentParser(description="长转写文本按字符预算切块（保留时间戳）")
    ap.add_argument("input", help="stamps 文本（subtitle_extract --format stamps）或纯文本")
    ap.add_argument("-o", "--output-dir", default="chunks", help="输出目录（默认 ./chunks）")
    ap.add_argument("--max-chars", type=int, default=12000,
                    help="每块最大字符数（默认 12000，约 6~10k token）")
    ap.add_argument("--overlap", type=int, default=1,
                    help="相邻块重叠的尾部段落数（默认 1，设 0 关闭）")
    args = ap.parse_args()

    if args.max_chars < 200:
        die("--max-chars 过小（至少 200）")
    src = Path(args.input)
    if not src.exists():
        die(f"输入不存在: {src}")
    text = src.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        die("输入为空")
    if ARROW_RE.search(text[:5000]):
        die("输入像 SRT/VTT：先跑 subtitle_extract.py <file> --format stamps 再切块")

    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    entries = []  # (text, sec|None)
    for b in raw_blocks:
        pieces = [b] if len(b) <= args.max_chars else split_oversize(b, args.max_chars)
        for piece in pieces:
            m = STAMP_RE.match(piece)
            entries.append((piece, stamp_seconds(m) if m else None))
    timed = any(sec is not None for _, sec in entries)

    # 组装块
    chunks, cur, cur_chars = [], [], 0
    for ent in entries:
        b = ent[0]
        sep = 2 if cur else 0
        if cur and cur_chars + sep + len(b) > args.max_chars:
            chunks.append(cur)
            overlap = cur[-args.overlap:] if args.overlap > 0 else []
            while overlap and sum(len(x[0]) + 2 for x in overlap) + len(b) > args.max_chars:
                overlap = overlap[1:]
            cur = list(overlap)
            cur_chars = sum(len(x[0]) + 2 for x in cur) - (2 if cur else 0)
            sep = 2 if cur else 0
        cur.append(ent)
        cur_chars += sep + len(b)
    if cur:
        chunks.append(cur)

    outdir = Path(args.output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    for old in list(outdir.glob("chunk_*.txt")) + [outdir / "manifest.tsv"]:
        if old.exists():
            old.unlink()

    rows = []
    for i, chunk_entries in enumerate(chunks, 1):
        name = f"chunk_{i:03d}.txt"
        content = "\n\n".join(text for text, _ in chunk_entries) + "\n"
        (outdir / name).write_text(content, encoding="utf-8")
        secs = [sec for _, sec in chunk_entries if sec is not None]
        start_ts = fmt_hms(min(secs)) if secs else "-"
        end_ts = fmt_hms(max(secs)) if secs else "-"
        rows.append((name, start_ts, end_ts, len(chunk_entries), len(content)))

    with (outdir / "manifest.tsv").open("w", encoding="utf-8") as fh:
        fh.write("chunk\tfile\tstart_ts\tend_ts\tblocks\tchars\n")
        for i, (name, a, b, nb, nc) in enumerate(rows, 1):
            fh.write(f"{i}\t{name}\t{a}\t{b}\t{nb}\t{nc}\n")

    print(f"[ok] {len(chunks)} 块 -> {outdir}  "
          f"(总字符 {sum(r[4] for r in rows)}, max_chars={args.max_chars}, "
          f"overlap={args.overlap}{', 含时间戳' if timed else ', 纯文本无时间戳'})")
    for i, (name, a, b, nb, nc) in enumerate(rows, 1):
        print(f"  {name}  {nc:>6} 字符  {a}–{b}  ({nb} 段)")
    print(f"[next] 逐块读入提炼要点，再汇总为总摘要；清单: {outdir / 'manifest.tsv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
