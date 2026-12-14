"""Writes the frame-coded test videos in `pages/media/` and checks that every frame reads back as its index.

Run from the repository: `uv run scripts/make_frame_video.py`.
"""

from __future__ import annotations

import argparse
import colorsys
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from servo_embedder_tests import video_frames as vf

MEDIA = Path(__file__).parent.parent / "src/servo_embedder_tests/pages/media"
RATE = 48000


def sound(video: vf.Video) -> np.ndarray:
    """Silence with a beep at the start of every second, in mono float samples."""
    samples = np.zeros(round(video.frames / vf.FPS * RATE), dtype=np.float32)
    length = round(vf.BEEP_SECONDS * RATE)
    fade = np.minimum(1, np.minimum(np.arange(length), np.arange(length)[::-1]) / (0.005 * RATE))
    for second in range(round(video.frames / vf.FPS)):
        t = np.arange(length) / RATE
        samples[second * RATE : second * RATE + length] = 0.5 * fade * np.sin(2 * np.pi * vf.beep_pitch(second) * t)
    return samples


def render(video: vf.Video, index: int, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> Image.Image:
    """The code cells on top; below, a colour that changes every second, the frame's index and time, and a bar that
    crosses the frame once a second."""
    width, height = video.width, video.height
    red, green, blue = colorsys.hsv_to_rgb((index // vf.FPS) * 0.1 % 1, 0.5, 0.6)
    image = Image.new("RGB", (width, height), (round(red * 255), round(green * 255), round(blue * 255)))
    draw = ImageDraw.Draw(image)
    for bit, value in enumerate(vf.cells(index)):
        column, row = bit % vf.COLUMNS, bit // vf.COLUMNS
        box = (
            round(column * width / vf.COLUMNS),
            round(row * height * vf.CELL_HEIGHT),
            round((column + 1) * width / vf.COLUMNS) - 1,
            round((row + 1) * height * vf.CELL_HEIGHT) - 1,
        )
        draw.rectangle(box, fill=(255, 255, 255) if value else (0, 0, 0))
    code_bottom = vf.ROWS * height * vf.CELL_HEIGHT
    draw.text(
        (width / 2, (code_bottom + height) / 2),
        f"#{index:03d}  {index / vf.FPS:.3f} s",
        font=font,
        fill="white",
        anchor="mm",
        stroke_width=3,
        stroke_fill="black",
    )
    bar, bar_height = index % vf.FPS * width // vf.FPS, height // 9
    draw.rectangle((bar, height - bar_height, bar + width // vf.FPS - 1, height - 1), fill="white")
    return image


def write(video: vf.Video, path: Path) -> None:
    font = ImageFont.load_default(size=min(video.height * 56 // 360, video.width * 56 // 640))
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
        codec.width, codec.height, codec.pix_fmt = video.width, video.height, "yuv420p"
        stream.time_base = Fraction(1, vf.FPS)
        audio = container.add_stream("aac", rate=RATE, layout="mono") if video.sound else None
        samples = sound(video) if video.sound else np.zeros(0, dtype=np.float32)
        written = 0
        for index in range(video.frames):
            frame = av.VideoFrame.from_image(render(video, index, font))
            frame.pts = index
            container.mux(stream.encode(frame))
            # The sound up to the end of this frame, in AAC's frames of 1024 samples.
            while audio is not None and written < min(samples.size, (index + 1) * RATE // vf.FPS):
                chunk = samples[written : written + 1024]
                piece = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="fltp", layout="mono")
                piece.sample_rate, piece.pts = RATE, written
                container.mux(audio.encode(piece))
                written += chunk.size
        container.mux(stream.encode(None))
        if audio is not None:
            container.mux(audio.encode(None))


def verify(video: vf.Video, path: Path) -> None:
    box = (0, 0, video.width, video.height)
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        count = 0
        for frame in container.decode(stream):
            count += 1
            expected = vf.frame_at(float(frame.pts * stream.time_base), video.frames)
            read = vf.read(frame.to_image(), box)
            if read != expected:
                raise SystemExit(f"{path.name}: frame at pts {frame.pts} reads as {read}, expected {expected}")
    if count != video.frames:
        raise SystemExit(f"{path.name}: {count} frames decoded, expected {video.frames}")
    if video.sound:
        with av.open(str(path)) as container:
            stream = container.streams.audio[0]
            decoded = np.concatenate([frame.to_ndarray()[0] for frame in container.decode(stream)])
            rate = stream.codec_context.sample_rate
        found = vf.beeps(decoded, rate)
        expected = list(range(round(video.frames / vf.FPS)))
        if [second for _, second in found] != expected or any(abs(t - s) > 0.01 for t, s in found):
            raise SystemExit(f"{path.name}: beeps at {found}, expected one at the start of each of {expected}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=MEDIA, help="directory to write the videos into")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for video in [vf.VIDEO, *vf.SIZES, vf.SOUND]:
        path = args.output / video.name
        write(video, path)
        verify(video, path)
        print(f"wrote {path} ({path.stat().st_size} bytes), {video.frames} frames read back")


if __name__ == "__main__":
    main()
