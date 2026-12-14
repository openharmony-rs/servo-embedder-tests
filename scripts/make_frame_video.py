"""Writes the frame-coded test video `pages/media/frames.mp4` and checks that every frame reads back as its index.

Run from the repository: `uv run scripts/make_frame_video.py`.
"""

from __future__ import annotations

import argparse
import colorsys
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont

from servo_embedder_tests import video_frames as vf

DEFAULT_OUTPUT = Path(__file__).parent.parent / "src/servo_embedder_tests/pages/media/frames.mp4"


def render(index: int, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> Image.Image:
    """The code cells on top; below, a colour that changes every second, the frame's index and time, and a bar that
    crosses the frame once a second."""
    red, green, blue = colorsys.hsv_to_rgb((index // vf.FPS) * 0.1 % 1, 0.5, 0.6)
    image = Image.new("RGB", (vf.WIDTH, vf.HEIGHT), (round(red * 255), round(green * 255), round(blue * 255)))
    draw = ImageDraw.Draw(image)
    for bit, value in enumerate(vf.cells(index)):
        x, y = bit % vf.COLUMNS * vf.CELL, bit // vf.COLUMNS * vf.CELL
        colour = (255, 255, 255) if value else (0, 0, 0)
        draw.rectangle((x, y, x + vf.CELL - 1, y + vf.CELL - 1), fill=colour)
    code_bottom = vf.ROWS * vf.CELL
    text = f"#{index:03d}  {index / vf.FPS:.3f} s"
    draw.text(
        (vf.WIDTH / 2, code_bottom + 70),
        text,
        font=font,
        fill="white",
        anchor="mm",
        stroke_width=3,
        stroke_fill="black",
    )
    bar = index % vf.FPS * vf.WIDTH // vf.FPS
    draw.rectangle((bar, vf.HEIGHT - 40, bar + vf.WIDTH // vf.FPS - 1, vf.HEIGHT - 1), fill="white")
    return image


def write(path: Path) -> None:
    font = ImageFont.load_default(size=56)
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), "w", options={"movflags": "+faststart"}) as container:
        stream = container.add_stream(
            "libx264",
            rate=vf.FPS,
            options={
                "crf": "18",
                "preset": "medium",
                "g": str(vf.FPS),
                "keyint_min": str(vf.FPS),
                "sc_threshold": "0",
                "bf": "0",
                "profile": "main",
            },
        )
        codec = stream.codec_context
        codec.width, codec.height, codec.pix_fmt = vf.WIDTH, vf.HEIGHT, "yuv420p"
        stream.time_base = Fraction(1, vf.FPS)
        for index in range(vf.FRAMES):
            frame = av.VideoFrame.from_image(render(index, font))
            frame.pts = index
            container.mux(stream.encode(frame))
        container.mux(stream.encode(None))


def verify(path: Path) -> None:
    box = (0, 0, vf.WIDTH, vf.HEIGHT)
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        count = 0
        for frame in container.decode(stream):
            count += 1
            expected = vf.frame_at(float(frame.pts * stream.time_base))
            read = vf.read(frame.to_image(), box)
            if read != expected:
                raise SystemExit(f"frame at pts {frame.pts} reads as {read}, expected {expected}")
    if count != vf.FRAMES:
        raise SystemExit(f"{count} frames decoded, expected {vf.FRAMES}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    write(args.output)
    verify(args.output)
    print(f"wrote {args.output} ({args.output.stat().st_size} bytes), {vf.FRAMES} frames read back")


if __name__ == "__main__":
    main()
