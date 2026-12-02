"""x-dub：给视频换语言配音 + 换字幕（edge-tts 免费语音，ffmpeg 渲染）。

  x-dub in.mp4 subs.en.srt --lang en                  全片
  x-dub in.mp4 subs.ja.srt --lang ja --test 60        先渲染前 60 秒看效果
  x-dub in.mp4 subs.th.srt --lang th --band-y 940     原片底部 940px 往下有硬字幕：模糊压暗后盖新字幕

输入的 SRT 是「已经翻译好的配音稿」：每一条 = 一段配音，按这条的开始时间对齐。
翻译时让 AI 按时长控制字数（见 PROMPTS.md 的 x-dub 一节），读不完的段会自动加快语速（最多 +45%，再用 atempo 兜底 15%）。
依赖：ffmpeg（带 libass 不需要）、pip install edge-tts numpy pillow；泰文等复杂文字需要 Pillow 带 raqm。
"""
import argparse
import asyncio
import json
import re
import subprocess
import wave
from pathlib import Path

SR = 24000
VOICE = {"en": "en-US-AndrewNeural", "ja": "ja-JP-KeitaNeural", "th": "th-TH-NiwatNeural", "zh": "zh-CN-YunxiNeural",
         "ko": "ko-KR-InJoonNeural", "es": "es-ES-AlvaroNeural", "fr": "fr-FR-HenriNeural", "de": "de-DE-ConradNeural"}
FONT = {"en": ("/System/Library/Fonts/HelveticaNeue.ttc", 1, 50),          # macOS 自带字体；别的系统用 --font
        "ja": ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0, 46),
        "th": ("/System/Library/Fonts/Supplemental/SukhumvitSet.ttc", 5, 50),
        "zh": ("/System/Library/Fonts/PingFang.ttc", 0, 46)}
SPACED = {"en", "th", "es", "fr", "de", "ko"}   # 按空格断行的语言


def sh(*a):
    subprocess.run([str(x) for x in a], check=True, capture_output=True)


def probe(p, what="format=duration"):
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", what, "-of", "csv=p=0", str(p)],
                          capture_output=True, text=True).stdout.strip()


def parse_srt(p):
    ts = lambda s: sum(float(x) * m for x, m in zip(s.replace(",", ".").split(":"), (3600, 60, 1)))
    out = []
    for blk in re.split(r"\n\s*\n", Path(p).read_text(encoding="utf-8-sig").strip()):
        lines = blk.strip().splitlines()
        i = next((k for k, l in enumerate(lines) if "-->" in l), None)
        if i is None:
            continue
        a, b = [x.strip() for x in lines[i].split("-->")]
        text = " ".join(l.strip() for l in lines[i + 1:] if l.strip())
        if text:
            out.append({"start": ts(a), "end": ts(b.split()[0]), "text": text})
    for k, c in enumerate(out):   # 可用时长 = 到下一段开始
        c["slot"] = (out[k + 1]["start"] if k + 1 < len(out) else c["end"] + 1) - c["start"]
    return out


def load_pcm(p):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32)


def make_dub(blocks, voice, work, limit, total):
    import edge_tts
    import numpy as np
    tts = lambda text, rate, out: asyncio.run(edge_tts.Communicate(text, voice, rate=f"{rate:+d}%").save(str(out)))
    track = np.zeros(int((limit or total) * SR) + SR, dtype=np.float32)
    placed, cursor = [], 0.0
    for i, b in enumerate(blocks):
        if limit and b["start"] >= limit:
            break
        mp3, slot, rate = work / f"b{i:04d}.mp3", b["slot"] * 0.97, 0
        if not mp3.exists():
            tts(b["text"], 0, mp3)
        d = float(probe(mp3))
        if d > slot:
            rate = min(45, int((d / slot - 1) * 100) + 3)
            tts(b["text"], rate, mp3)
            d = float(probe(mp3))
        pcm = load_pcm(mp3)
        if d > slot * 1.03:
            fixed = work / f"b{i:04d}_t.wav"
            sh("ffmpeg", "-v", "error", "-y", "-i", mp3, "-filter:a", f"atempo={min(1.15, d / slot):.3f}",
               "-ar", SR, "-ac", 1, fixed)
            pcm = load_pcm(fixed)
        start = max(b["start"], cursor)
        i0 = int(start * SR)
        if i0 + len(pcm) > len(track):
            track = np.concatenate([track, np.zeros(i0 + len(pcm) - len(track) + SR, dtype=np.float32)])
        track[i0:i0 + len(pcm)] += pcm
        end = start + len(pcm) / SR
        placed.append({"start": round(start, 2), "end": round(end, 2), "text": b["text"], "rate": rate,
                       "late": round(start - b["start"], 2)})
        cursor = end + 0.1
    wav = work / "dub.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(np.clip(track, -32768, 32767).astype(np.int16).tobytes())
    return wav, placed


def wrap(text, font, spaced, draw, maxw):
    units, sep = (text.split(" "), " ") if spaced else (list(text), "")
    lines, cur = [], ""
    for u in units:
        t = (cur + sep + u) if cur else u
        if draw.textlength(t, font=font) <= maxw:
            cur = t
            continue
        if cur:
            lines.append(cur)
        cur = u
        while draw.textlength(cur, font=font) > maxw:   # 没空格的长串：硬切
            k = len(cur)
            while k > 1 and draw.textlength(cur[:k], font=font) > maxw:
                k -= 1
            lines.append(cur[:k]); cur = cur[k:]
    if cur:
        lines.append(cur)
    return lines


def make_subs(placed, work, total, font, spaced, W, H, band_h, out_srt):
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    blank = work / "blank.png"
    Image.new("RGBA", (W, band_h), (0, 0, 0, 0)).save(blank)
    seq, srt, t, n = [], [], 0.0, 0
    lh = int(font.size * 1.35)
    for p in placed:
        lines = wrap(p["text"], font, spaced, d, W * 0.85)
        chunks = [lines[i:i + 2] for i in range(0, len(lines), 2)]   # 一屏最多 2 行
        L = sum(len("".join(c)) for c in chunks) or 1
        s = p["start"]
        for c in chunks:
            e = s + (p["end"] - p["start"]) * len("".join(c)) / L
            if s > t:
                seq.append((blank, s - t))
            img = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
            dr = ImageDraw.Draw(img)
            y0 = (band_h - lh * len(c)) // 2
            for i, ln in enumerate(c):
                dr.text(((W - dr.textlength(ln, font=font)) / 2, y0 + i * lh), ln, font=font,
                        fill=(255, 255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0, 255))
            png = work / f"s{n:05d}.png"
            img.save(png)
            seq.append((png, e - s))
            srt.append((s, e, "\n".join(c)))
            t, n, s = e, n + 1, e
    if total > t:
        seq.append((blank, total - t))
    lst = work / "subs.txt"
    lst.write_text("ffconcat version 1.0\n" + "".join(f"file '{p}'\nduration {du:.3f}\n" for p, du in seq) + f"file '{blank}'\n")
    f = lambda x: f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{int(x * 1000 % 1000):03d}"
    out_srt.write_text("".join(f"{i + 1}\n{f(a)} --> {f(b)}\n{tx}\n\n" for i, (a, b, tx) in enumerate(srt)))
    return lst


def render(src, wav, subs, out, limit, W, H, band_y, bg_vol):
    lim = ["-t", limit] if limit else []
    band = (f"[v1]crop={W}:{H - band_y}:0:{band_y},boxblur=luma_radius=28:luma_power=3,"
            f"colorchannelmixer=rr=0.55:gg=0.55:bb=0.55[band];[v0][band]overlay=0:{band_y}[vb];") if band_y < H else "[v1]nullsink;[v0]null[vb];"
    ystart = band_y if band_y < H else H - int(H * 0.13)
    fc = (f"[0:v]split[v0][v1];{band}[vb][2:v]overlay=0:{ystart}:eof_action=pass,format=yuv420p[v];"
          f"[0:a]volume={bg_vol}[bg];[1:a]volume=1.6[fg];[bg][fg]amix=inputs=2:duration=first:normalize=0,"
          f"loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    import platform
    venc = ["-c:v", "h264_videotoolbox", "-b:v", "3500k"] if platform.system() == "Darwin" else ["-c:v", "libx264", "-crf", "21"]
    sh("ffmpeg", "-v", "error", "-y", *lim, "-i", src, *lim, "-i", wav, "-f", "concat", "-safe", 0, "-i", subs,
       "-filter_complex", fc, "-map", "[v]", "-map", "[a]", *lim, *venc, "-profile:v", "high",
       "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out)


def main(argv=None):
    from PIL import ImageFont
    ap = argparse.ArgumentParser(prog="x-dub", description="视频换语言配音+字幕",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("video")
    ap.add_argument("srt", help="翻译好的配音稿 SRT")
    ap.add_argument("--lang", required=True, help="en / ja / th / zh / ko / es / fr / de …")
    ap.add_argument("--voice", help="edge-tts 声音名，默认按语言选；edge-tts --list-voices 看全部")
    ap.add_argument("--font", help="字体文件路径（默认用 macOS 自带）")
    ap.add_argument("--font-index", type=int, default=0)
    ap.add_argument("--font-size", type=int)
    ap.add_argument("--band-y", type=int, help="原片硬字幕从第几像素往下，遮掉它；不给就不遮，字幕放底部")
    ap.add_argument("--bg-vol", type=float, default=0.12, help="原声保留音量（默认 12%%）")
    ap.add_argument("--test", type=float, default=0, help="只渲染前 N 秒")
    ap.add_argument("-o", "--out")
    a = ap.parse_args(argv)

    src = Path(a.video)
    W, H = [int(x) for x in probe(src, "stream=width,height").splitlines()[0].split(",")[:2]]
    total = float(probe(src))
    voice = a.voice or VOICE.get(a.lang) or ap.error(f"{a.lang} 没有默认声音，用 --voice 指定")
    fpath, fidx, fsize = (a.font, a.font_index, a.font_size or 48) if a.font else FONT.get(a.lang, FONT["en"])
    font = ImageFont.truetype(fpath, a.font_size or fsize, index=fidx,
                              layout_engine=ImageFont.Layout.RAQM if ImageFont.core.HAVE_RAQM else ImageFont.Layout.BASIC)
    band_y = a.band_y if a.band_y is not None else H
    band_h = (H - band_y) if band_y < H else int(H * 0.13)
    work = src.with_name(f"{src.stem}.dub_{a.lang}")
    work.mkdir(exist_ok=True)
    blocks = parse_srt(a.srt)
    wav, placed = make_dub(blocks, voice, work, a.test, total)
    late = [p for p in placed if p["late"] > 1.5]
    print(f"{len(placed)} 段，最大加速 +{max((p['rate'] for p in placed), default=0)}%，"
          f"比原时间晚 >1.5s 的 {len(late)} 段，配音结束 {placed[-1]['end']:.0f}s / 原片 {total:.0f}s")
    json.dump(placed, open(work / "placed.json", "w"), ensure_ascii=False, indent=1)
    out = Path(a.out) if a.out else src.with_name(f"{src.stem}.{a.lang}{'.test' if a.test else ''}.mp4")
    out_srt = out.with_name(out.stem + ".subs.srt")   # 不能和输入 SRT 同名
    subs = make_subs(placed, work, a.test or total, font, a.lang in SPACED, W, H, band_h, out_srt)
    render(src, wav, subs, out, a.test, W, H, band_y, a.bg_vol)
    print(f"→ {out}  {out.stat().st_size / 1e6:.0f} MB   字幕 → {out_srt}")


if __name__ == "__main__":
    main()
