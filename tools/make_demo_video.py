#!/usr/bin/env python3
"""生成内置演示原片 static/demo/demo-quarter.mp4。

画面为 480x270、共 90 个整秒，每一帧都清晰显示对应的画面整秒与 mm:ss，
便于在没有真实比赛录像时体验“按画面整秒录入开表/停表/拨表”。

依赖：pillow、imageio-ffmpeg（后者自带 ffmpeg 二进制，无需系统安装 ffmpeg）。
用法：
    python tools/make_demo_video.py [--seconds 90] [--out static/demo/demo-quarter.mp4]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

W, H = 480, 270


def load_font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def draw_frame(sec: int, total: int) -> Image.Image:
    img = Image.new("RGB", (W, H), "#0b1220")
    d = ImageDraw.Draw(img)

    # 背景装饰：中央淡色圆环 + 底部球场线条
    d.ellipse((W // 2 - 120, 70, W // 2 + 120, 310), outline="#16264a", width=2)
    d.line((0, 210, W, 210), fill="#16264a", width=2)
    d.line((W // 2, 210, W // 2, H), fill="#16264a", width=2)

    # 顶部记分条
    d.rectangle((0, 0, W, 46), fill="#111c33")
    font_top = load_font(FONT_BOLD, 17)
    d.text((16, 13), "篮球技术台 · 演示原片", font=font_top, fill="#e6edf9")
    d.text((W - 16, 13), "第 1 节", font=font_top, fill="#93c5fd", anchor="ra")

    # 主时间读数
    mm, ss = divmod(sec, 60)
    clock_text = f"{mm:02d}:{ss:02d}"
    font_clock = load_font(FONT_BOLD, 92)
    d.text((W // 2, 118), clock_text, font=font_clock, fill="#ffffff", anchor="mm")

    # 整秒标注
    font_sec = load_font(FONT_BOLD, 26)
    d.text((W // 2, 178), f"画面整秒 {sec} / {total - 1}", font=font_sec,
           fill="#93c5fd", anchor="mm")

    # 进度条
    bar_x0, bar_x1, bar_y = 48, W - 48, 238
    d.rounded_rectangle((bar_x0, bar_y - 7, bar_x1, bar_y + 7), radius=7,
                         fill="#1e293b", outline="#334155")
    ratio = sec / max(1, total - 1)
    fill_x1 = bar_x0 + int((bar_x1 - bar_x0) * ratio)
    if fill_x1 > bar_x0:
        d.rounded_rectangle((bar_x0, bar_y - 7, fill_x1, bar_y + 7), radius=7,
                            fill="#1d4ed8")

    # 角标
    font_small = load_font(FONT_REG, 13)
    d.text((12, H - 20), "DEMO QUARTER", font=font_small, fill="#5b6b85")
    d.text((W - 12, H - 20), f"frame {sec + 1:03d}", font=font_small,
           fill="#5b6b85", anchor="ra")
    return img


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--out", type=str, default=str(REPO_ROOT / "static" / "demo" / "demo-quarter.mp4"))
    args = parser.parse_args()

    total = max(2, args.seconds)
    out = Path(args.out)
    if not out.is_absolute():
        out = REPO_ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)

    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    build_dir = Path(tempfile.mkdtemp(prefix="demo-frames-"))
    try:
        for sec in range(total):
            frame = draw_frame(sec, total)
            frame.save(build_dir / f"frame_{sec + 1:04d}.png")
        print(f"已生成 {total} 帧到 {build_dir}")

        cmd = [
            ffmpeg, "-y",
            "-framerate", "1",
            "-i", str(build_dir / "frame_%04d.png"),
            "-vf", "fps=30,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-movflags", "+faststart",
            str(out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr[-4000:])
            raise SystemExit("ffmpeg 编码失败")
        size_kb = out.stat().st_size / 1024
        print(f"演示视频已生成：{out}（{size_kb:.0f} KB，{total}s）")

        probe = subprocess.run([ffmpeg, "-hide_banner", "-i", str(out)],
                               capture_output=True, text=True)
        for line in probe.stderr.splitlines():
            if "Duration" in line or "Stream" in line:
                print(line.strip())
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
