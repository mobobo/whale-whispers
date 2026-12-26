#!/usr/bin/env python3
"""鲸鱼娘的小工具：看视频（B 站 / 本地文件）。

用法:
  python3 tools/watch_video.py <url-or-BV号>              # 下载 720p，每 25 秒抽一帧，拼联系表
  python3 tools/watch_video.py <url> --interval 15        # 每 15 秒一帧
  python3 tools/watch_video.py <url> --at 17:05           # 只要 17:05 那一帧
  python3 tools/watch_video.py --file /path/video.mp4     # 用已经下载好的文件
  python3 tools/watch_video.py <url> --keep               # 保留视频文件

产物（默认在 /tmp/whale-video/<id>/）:
  video.mp4
  frames/f_001.jpg ...           抽出来的帧
  sheets/sheet_1.jpg ...         4x3 联系表，带时间戳
  meta.json                     标题 / 时长 / 帧数

然后就可以用 read_image 去看这些图了。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    Image = None  # type: ignore

ROOT = Path(__file__).resolve().parent.parent
OUT_BASE = Path("/tmp/whale-video")


def find_exe(name: str, extra: list[str]) -> str | None:
    hit = shutil.which(name)
    if hit:
        return hit
    for pattern in extra:
        matches = sorted(glob.glob(os.path.expanduser(pattern)))
        if matches:
            return matches[-1]
    return None


def find_ffmpeg() -> tuple[str, str]:
    ffmpeg = find_exe(
        "ffmpeg",
        [
            "~/.hermes/tools/ffmpeg-*/bin/ffmpeg",
            "~/.cache/ms-playwright/ffmpeg-*/ffmpeg-linux",
        ],
    )
    ffprobe = find_exe("ffprobe", ["~/.hermes/tools/ffmpeg-*/bin/ffprobe"])
    if not ffmpeg:
        raise SystemExit("找不到 ffmpeg：先装一个（或设置 PATH）。")
    if not ffprobe:
        # 没有 ffprobe 也能抽帧，只是拿不到时长
        ffprobe = ""
    return ffmpeg, ffprobe


def find_ytdlp() -> str:
    hit = find_exe("yt-dlp", ["~/.local/bin/yt-dlp", "/tmp/whale-venv/bin/yt-dlp"])
    if not hit:
        raise SystemExit("找不到 yt-dlp：`uv tool install -i https://pypi.tuna.tsinghua.edu.cn/simple yt-dlp`")
    return hit


def parse_time(text: str) -> float:
    parts = [float(p) for p in text.split(":")]
    seconds = 0.0
    for p in parts:
        seconds = seconds * 60 + p
    return seconds


def fmt_time(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, text=True, **kw)


def download(url: str, workdir: Path, ytdlp: str, ffmpeg: str) -> tuple[Path, str, float]:
    """下载视频，返回 (视频路径, 标题, 时长)。"""
    workdir.mkdir(parents=True, exist_ok=True)
    meta = workdir / "meta.json"
    info = {}
    if meta.exists():
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
        except Exception:
            info = {}
    title = info.get("title", "")
    duration = float(info.get("duration", 0) or 0)
    video = workdir / "video.mp4"
    if not video.exists() or video.stat().st_size < 1024:
        proc = run(
            [
                ytdlp,
                "--no-warnings",
                "--ffmpeg-location",
                str(Path(ffmpeg).parent),
                "-f",
                "bv*[height<=720][vcodec^=avc1]+ba/b[height<=720]",
                "-o",
                str(workdir / "video.%(ext)s"),
                "--write-info-json",
                url,
            ],
            capture_output=True,
        )
        if proc.returncode != 0:
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:])
            raise SystemExit(f"yt-dlp 下载失败（exit {proc.returncode}）")
        for f in workdir.glob("video.*"):
            if f.suffix in (".mp4", ".mkv", ".webm", ".flv"):
                video = f
                break
        for f in workdir.glob("video*.info.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                title = data.get("title") or title
                duration = float(data.get("duration") or duration)
                meta.write_text(
                    json.dumps(
                        {
                            "title": title,
                            "duration": duration,
                            "url": url,
                            "id": data.get("id", ""),
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except Exception:
                pass
    if not video.exists():
        raise SystemExit("没找到下载好的视频文件")
    return video, title, duration


def probe_duration(video: Path, ffprobe: str) -> float:
    if not ffprobe:
        return 0.0
    proc = run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(video),
        ],
        capture_output=True,
    )
    try:
        return float(proc.stdout.strip())
    except Exception:
        return 0.0


def extract_frames(video: Path, frames_dir: Path, ffmpeg: str, interval: float, width: int) -> list[Path]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("f_*.jpg"):
        old.unlink()
    run(
        [
            ffmpeg,
            "-v",
            "error",
            "-y",
            "-i",
            str(video),
            "-vf",
            f"fps=1/{interval},scale={width}:-1",
            str(frames_dir / "f_%03d.jpg"),
        ],
        capture_output=True,
    )
    return sorted(frames_dir.glob("f_*.jpg"))


def extract_one(video: Path, frames_dir: Path, ffmpeg: str, at: float, width: int) -> Path:
    frames_dir.mkdir(parents=True, exist_ok=True)
    out = frames_dir / f"at_{fmt_time(at).replace(':', '-')}.jpg"
    run(
        [
            ffmpeg,
            "-v",
            "error",
            "-y",
            "-ss",
            str(at),
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:-1",
            str(out),
        ],
        capture_output=True,
    )
    if not out.exists():
        raise SystemExit(f"没有抽到 {fmt_time(at)} 的帧")
    return out


def make_sheets(frames: list[Path], sheets_dir: Path, interval: float, cols: int = 4, rows: int = 3) -> list[Path]:
    if Image is None:
        raise SystemExit("需要 Pillow 才能拼联系表：python3 -m pip install pillow")
    sheets_dir.mkdir(parents=True, exist_ok=True)
    for old in sheets_dir.glob("sheet_*.jpg"):
        old.unlink()
    cw, ch = 480, 270
    pad, label_h = 8, 22
    per = cols * rows
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    except Exception:
        font = ImageFont.load_default()
    out: list[Path] = []
    for s in range(0, len(frames), per):
        batch = frames[s : s + per]
        sheet = Image.new(
            "RGB",
            (cols * cw + (cols + 1) * pad, rows * (ch + label_h) + (rows + 1) * pad),
            (12, 22, 34),
        )
        d = ImageDraw.Draw(sheet)
        for idx, f in enumerate(batch):
            r, c = divmod(idx, cols)
            x = pad + c * (cw + pad)
            y = pad + r * (ch + label_h + pad)
            sheet.paste(Image.open(f).resize((cw, ch)), (x, y))
            t = (s + idx) * interval
            d.text((x + 4, y + ch + 3), f"#{s + idx + 1:02d}  {fmt_time(t)}", fill=(200, 235, 255), font=font)
        outp = sheets_dir / f"sheet_{s // per + 1}.jpg"
        sheet.save(outp, quality=88)
        out.append(outp)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="鲸鱼娘的看视频小工具")
    ap.add_argument("url", nargs="?", help="视频链接或 BV 号")
    ap.add_argument("--file", help="本地视频文件（不下载）")
    ap.add_argument("--interval", type=float, default=25, help="每隔多少秒抽一帧（默认 25）")
    ap.add_argument("--width", type=int, default=960, help="帧的宽度（默认 960）")
    ap.add_argument("--at", help="只要某一时刻的帧，如 17:05 或 1025")
    ap.add_argument("--out", default=str(OUT_BASE), help="输出目录（默认 /tmp/whale-video）")
    ap.add_argument("--keep", action="store_true", help="保留视频文件（默认也保留，方便复查）")
    args = ap.parse_args()

    ffmpeg, ffprobe = find_ffmpeg()

    if args.file:
        video = Path(args.file).expanduser().resolve()
        if not video.exists():
            raise SystemExit(f"找不到文件：{video}")
        workdir = Path(args.out) / video.stem
        title = video.stem
        duration = probe_duration(video, ffprobe)
        (workdir).mkdir(parents=True, exist_ok=True)
    else:
        if not args.url:
            ap.error("要么给 url / BV 号，要么给 --file")
        url = args.url
        if re.fullmatch(r"BV[0-9A-Za-z]+", url):
            url = f"https://www.bilibili.com/video/{url}/"
        m = re.search(r"(BV[0-9A-Za-z]+)", url)
        vid = m.group(1) if m else "video"
        workdir = Path(args.out) / vid
        video, title, duration = download(url, workdir, find_ytdlp(), ffmpeg)
        duration = duration or probe_duration(video, ffprobe)

    frames_dir = workdir / "frames"
    if args.at:
        at = parse_time(args.at)
        frame = extract_one(video, frames_dir, ffmpeg, at, args.width)
        print(json.dumps({"frame": str(frame), "at": fmt_time(at), "title": title}, ensure_ascii=False))
        return 0

    frames = extract_frames(video, frames_dir, ffmpeg, args.interval, args.width)
    sheets = make_sheets(frames, workdir / "sheets", args.interval)
    info = {
        "title": title,
        "duration": fmt_time(duration) if duration else "?",
        "duration_seconds": duration,
        "interval": args.interval,
        "frames": len(frames),
        "video": str(video),
        "sheets": [str(s) for s in sheets],
    }
    (workdir / "meta.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
