#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""transcribe_audio.py — 无字幕音视频的本地转写兜底 (faster-whisper)

读取任意 ffmpeg 可解码的音频/视频，输出带时间戳的 SRT，可直接交给
subtitle_extract.py 清洗。长音频按静音点切块并缓存每块结果，可断点续跑。

用法:
  python3 scripts/transcribe_audio.py audio.m4a -o video.srt --lang zh --model medium
  python3 scripts/transcribe_audio.py video.mp4 -o video.srt --chunk-sec 180 \
      --hotwords "ETF,纳斯达克,美联储" --initial-prompt "以下是中文投资周记口播"
  python3 scripts/transcribe_audio.py audio.wav -o video.srt --clean-cache --force

依赖: faster-whisper（本环境已装 1.2.1）、ffmpeg/ffprobe。
模型权重首次使用时从 HF_ENDPOINT（未设置则默认 https://hf-mirror.com）下载到
~/.cache/huggingface。模型体积参考: tiny≈75MB, small≈484MB, medium≈1.5GB,
large-v3-turbo≈1.6GB；CPU 上 int8 跑长音频较慢，先用 --model medium 评估。

退出码: 0 成功; 1 参数/依赖/转写失败; 2 未转写出任何条目。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# 必须在 import faster_whisper 之前设置：本机 huggingface.co 直连不通
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

SILENCE_END_RE = re.compile(r"silence_end:\s*([\d.]+)")


def die(msg: str, code: int = 1):
    sys.stderr.write(f"[error] {msg}\n")
    sys.exit(code)


def fmt_hms(sec: float) -> str:
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def srt_ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def run(cmd, timeout=None):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def probe_duration(path: Path) -> float:
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)])
    try:
        d = float((r.stdout or "").strip())
    except ValueError:
        die(f"ffprobe 读不出时长: {path}\n{(r.stderr or '').strip()[-300:]}")
    if d <= 0:
        die(f"ffprobe 返回无效时长: {path}")
    return d


def default_cache_dir(src: Path) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    h = hashlib.sha1(str(src.resolve()).encode("utf-8")).hexdigest()[:12]
    return base / "content-summary" / "transcribe" / f"{src.stem}-{h}"


def make_wav(src: Path, wav: Path):
    """转成 16k 单声道 wav（已存在则复用，便于续跑）。"""
    if wav.exists() and wav.stat().st_size > 1000:
        return
    r = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
             "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
    if r.returncode != 0 or not wav.exists():
        die(f"ffmpeg 转 wav 失败:\n{(r.stderr or '').strip()[-400:]}")


def detect_silences(wav: Path, noise_db: float = -35.0, min_dur: float = 0.5):
    """返回静音结束时间点（秒），作为切块候选。"""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav),
             "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
             "-f", "null", "-"])
    return sorted(float(m.group(1)) for m in SILENCE_END_RE.finditer(r.stderr or ""))


def find_split_points(duration: float, silences, target: float):
    """在静音点里挑切点：每个目标边界附近选最近的静音点，无合适静音则硬切。"""
    points, last = [], 0.0
    cands = [t for t in silences if 0.5 < t < duration - 0.5]
    while duration - last > target * 1.5:
        lo = last + max(20.0, target * 0.5)
        hi = last + target * 1.5
        window = [t for t in cands if lo <= t <= hi]
        p = min(window, key=lambda t: abs(t - (last + target))) if window else last + target
        points.append(round(p, 3))
        last = p
    return points


def slice_wav(wav: Path, start: float, end: float, out: Path):
    if out.exists() and out.stat().st_size > 1000:
        return
    r = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav),
             "-ss", f"{start:.3f}", "-t", f"{max(0.05, end - start):.3f}",
             "-c:a", "pcm_s16le", str(out)])
    if r.returncode != 0 or not out.exists():
        die(f"ffmpeg 切块失败 ({start:.1f}-{end:.1f}):\n{(r.stderr or '').strip()[-300:]}")


def load_wav_16k_mono(path: Path):
    """读 16k 单声道 16bit wav 为 float32 数组。
    本机 faster-whisper 的 av 解码路径因 av 版本不兼容报 metadata_errors，
    直接传 numpy 数组绕开 PyAV。"""
    import wave
    import numpy as np
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"期望 16k/mono/pcm16 wav，得到 {w.getframerate()}Hz "
                             f"{w.getnchannels()}ch {w.getsampwidth() * 8}bit")
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_one(model, audio: Path, args):
    lang = None if args.lang in ("auto", "none", "") else args.lang
    samples = load_wav_16k_mono(audio)
    segments, _info = model.transcribe(
        samples,
        language=lang,
        beam_size=args.beam_size,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        condition_on_previous_text=False,
        initial_prompt=args.initial_prompt or None,
        hotwords=args.hotwords or None,
    )
    out = []
    for seg in segments:
        text = " ".join((seg.text or "").split())
        if text:
            out.append({"start": round(float(seg.start), 3),
                        "end": round(float(seg.end), 3),
                        "text": text})
    return out


def load_chunk_cache(path: Path, start: float, end: float):
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if abs(float(data.get("start", -1)) - start) > 0.2:
            return None
        if abs(float(data.get("end", -1)) - end) > 0.2:
            return None
        return data.get("segments")
    except Exception:
        return None


def save_json(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def write_srt(segments, path: Path):
    blocks = []
    for i, seg in enumerate(segments, 1):
        start = max(0.0, float(seg["start"]))
        end = max(start + 0.2, float(seg["end"]))
        text = " ".join(str(seg["text"]).replace("\n", " ").split())
        blocks.append(f"{i}\n{srt_ts(start)} --> {srt_ts(end)}\n{text}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(
        description="音视频 -> 带时间戳 SRT（faster-whisper 本地转写兜底）")
    ap.add_argument("input", help="音频/视频文件路径（ffmpeg 可解码即可）")
    ap.add_argument("-o", "--output", help="输出 SRT 路径（默认与输入同名 .srt）")
    ap.add_argument("--model", default="medium",
                    help="模型名: tiny/base/small/medium/large-v3/large-v3-turbo 或本地模型路径（默认 medium）")
    ap.add_argument("--lang", default="zh", help="语言代码如 zh/en，或 auto（默认 zh）")
    ap.add_argument("--device", default="auto", help="cpu/cuda/auto（默认 auto）")
    ap.add_argument("--compute-type", default="int8",
                    help="int8/int8_float16/float16/float32（CPU 用 int8，GPU 可 float16）")
    ap.add_argument("--beam-size", type=int, default=5, help="beam size（默认 5）")
    ap.add_argument("--hotwords", help="热词（逗号/空格分隔专名，提升识别率）")
    ap.add_argument("--initial-prompt", help="提示语（领域/风格说明，帮助专名与术语）")
    ap.add_argument("--chunk-sec", type=float, default=180.0,
                    help="长音频按静音点切块的目标秒数；0=不切块（默认 180）")
    ap.add_argument("--cpu-threads", type=int, default=0, help="CPU 线程数（0=自动）")
    ap.add_argument("--cache-dir", help="切块与中间结果缓存目录（默认 ~/.cache/content-summary/transcribe/<name>-<hash>）")
    ap.add_argument("--force", action="store_true", help="忽略缓存重新转写")
    ap.add_argument("--clean-cache", action="store_true", help="成功后删除缓存目录")
    args = ap.parse_args()

    src = Path(args.input)
    if not src.exists():
        die(f"输入不存在: {src}")
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            die(f"缺少 {tool}")
    out = Path(args.output) if args.output else src.with_suffix(".srt")
    out.parent.mkdir(parents=True, exist_ok=True)

    cache_dir = Path(args.cache_dir) if args.cache_dir else default_cache_dir(src)
    cache_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    duration = probe_duration(src)
    print(f"[input] {src.name} 时长 {fmt_hms(duration)} -> {out}", flush=True)
    print(f"[cache] {cache_dir}  HF_ENDPOINT={os.environ.get('HF_ENDPOINT')}", flush=True)

    wav = cache_dir / "full_16k.wav"
    make_wav(src, wav)

    # 切块计划
    if args.chunk_sec and duration > args.chunk_sec * 1.5:
        silences = detect_silences(wav)
        points = find_split_points(duration, silences, args.chunk_sec)
        bounds = [0.0] + points + [duration]
        print(f"[split] 静音点 {len(silences)} 个 -> 切 {len(bounds) - 1} 块 "
              f"(目标 {args.chunk_sec:.0f}s)", flush=True)
    else:
        bounds = [0.0, duration]
        print("[split] 时长短或已禁用切块 -> 整段转写", flush=True)

    chunks = []
    for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
        if b - a < 0.05:
            continue
        if len(bounds) == 2:
            audio = wav  # 整段直接用 full wav
        else:
            audio = cache_dir / f"audio_{i:03d}.wav"
            slice_wav(wav, a, b, audio)
        chunks.append({"idx": i, "audio": audio, "start": a, "end": b})

    # 只加载模型：有需要转写的块时（缓存键含影响输出的参数，避免切模型/热词后误用旧缓存）
    arg_tag = hashlib.sha1(json.dumps(
        [args.model, args.lang, args.beam_size, args.hotwords or "",
         args.initial_prompt or ""], ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:8]
    pending = []
    for c in chunks:
        c["cache"] = cache_dir / f"chunk_{c['idx']:03d}_{arg_tag}.json"
        cached = None if args.force else load_chunk_cache(c["cache"], c["start"], c["end"])
        c["segments"] = cached
        if cached is None:
            pending.append(c)

    model = None
    if pending:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            die("未安装 faster-whisper；本环境应已装（faster_whisper 1.2.1），"
                "缺失时 pip install -i https://pypi.tuna.tsinghua.edu.cn/simple faster-whisper")
        print(f"[model] 加载 {args.model} device={args.device} compute={args.compute_type}", flush=True)
        if not Path(args.model).exists() and args.model not in {
                "tiny", "tiny.en", "base", "base.en", "small", "small.en",
                "medium", "medium.en", "large-v1", "large-v2", "large-v3",
                "large", "large-v3-turbo", "turbo",
                "distil-large-v2", "distil-medium.en", "distil-small.en",
                "distil-large-v3", "distil-large-v3.5"}:
            sys.stderr.write(f"[warn] 未知模型名 {args.model}；将按本地路径/模型仓库名尝试\n")
        sys.stderr.write("[info] 首次使用会从 HF_ENDPOINT 下载模型权重（未缓存时）\n")
        try:
            model = WhisperModel(args.model, device=args.device,
                                 compute_type=args.compute_type,
                                 cpu_threads=args.cpu_threads or 0)
        except Exception as e:
            die(f"模型加载失败（检查网络/HF_ENDPOINT/内存）: {e}")

    # 逐块转写（已有缓存则跳过）
    for pos, c in enumerate(chunks, 1):
        if c["segments"] is not None:
            print(f"[chunk {pos}/{len(chunks)}] {fmt_hms(c['start'])}-{fmt_hms(c['end'])} "
                  f"命中缓存 ({len(c['segments'])} 段)", flush=True)
            continue
        t1 = time.time()
        print(f"[chunk {pos}/{len(chunks)}] {fmt_hms(c['start'])}-{fmt_hms(c['end'])} "
              f"转写中...", flush=True)
        rel = transcribe_one(model, c["audio"], args)
        abs_segs = [{"start": round(c["start"] + s["start"], 3),
                    "end": round(c["start"] + s["end"], 3),
                    "text": s["text"]} for s in rel]
        save_json(c["cache"], {"start": c["start"], "end": c["end"],
                               "segments": abs_segs})
        c["segments"] = abs_segs
        print(f"       -> {len(abs_segs)} 段, {time.time() - t1:.1f}s", flush=True)

    segments = []
    for c in chunks:
        segments.extend(c["segments"] or [])
    segments.sort(key=lambda s: (s["start"], s["end"]))

    if not segments:
        die("转写结果为空：检查 --lang / 音频是否有声音 / 换模型", code=2)

    write_srt(segments, out)
    elapsed = time.time() - t0
    print(f"[done] {len(segments)} 段 -> {out}  用时 {elapsed:.0f}s "
          f"(音频 {fmt_hms(duration)}, 约 {duration / max(elapsed, 1e-6):.2f}x 实时)", flush=True)
    print(f"[next] python3 scripts/subtitle_extract.py {out} --format stamps --stats", flush=True)
    if args.clean_cache:
        shutil.rmtree(cache_dir, ignore_errors=True)
        print(f"[cache] 已清理 {cache_dir}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
