"""Frame-coded test videos: each frame shows its own index as black and white cells.

A screenshot, a screen recording or a canvas in the page then tells which frame of the video is on screen. The cells
fill the top of the frame, `COLUMNS` x `ROWS` of them, each an eighth of its width and `CELL_HEIGHT` of its height, read
left to right and top to bottom: `INDEX_BITS` bits of the index, most significant first, then four check bits, so that
a frame caught while scaling, compressed into grey or not drawn at all reads as no frame rather than as a wrong one.
`pages/media/video.html` reads them the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

FPS = 30
COLUMNS, ROWS = 8, 2
CELL_HEIGHT = 2 / 9
INDEX_BITS = COLUMNS * ROWS - 4
# A cell darker than DARK reads as 0, lighter than LIGHT as 1; one in between makes the frame unreadable.
DARK, LIGHT = 80, 176

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Video:
    """A frame-coded video in `pages/media/`."""

    name: str
    width: int
    height: int
    frames: int
    # Whether it has a sound track with a beep at the start of every second (`beep_pitch`).
    sound: bool = False

    def __str__(self) -> str:
        return f"{self.width}x{self.height}"


VIDEO = Video("frames.mp4", 640, 360, 10 * FPS)
# The same at other sizes: heights that are and aren't multiples of 16 and 32, to which decoders may or may not pad
# their planes; widths that aren't multiples of 16; portrait; HD.
SIZES = [
    Video(f"frames-{width}x{height}.mp4", width, height, 6 * FPS)
    for width, height in ((320, 240), (350, 198), (360, 640), (640, 480), (1280, 720), (1920, 1080))
]
SOUND = Video("frames-sound.mp4", 640, 360, 10 * FPS, sound=True)
FRAMES = VIDEO.frames
BEEP_SECONDS = 0.1


def beep_pitch(second: int) -> float:
    """The pitch in Hz of the beep that starts second `second` of a video with sound."""
    return 500.0 + 100.0 * second


def beeps(samples: np.ndarray, rate: int) -> list[tuple[float, int]]:
    """(time in seconds, second it starts) of each beep in mono `samples`, from where it gets loud and its pitch.
    Beeps whose pitch is not one of `beep_pitch` are left out."""
    window = int(rate * 0.005)
    loudness = np.sqrt(np.convolve(samples.astype(np.float64) ** 2, np.ones(window) / window, mode="same"))
    threshold = max(0.1 * float(loudness.max(initial=0.0)), 1e-4)
    found = []
    position = 0
    while (above := np.flatnonzero(loudness[position:] > threshold)).size:
        start = position + int(above[0])
        piece = samples[start + window : start + int(rate * BEEP_SECONDS) - window]
        if piece.size > window:
            spectrum = np.abs(np.fft.rfft(piece * np.hanning(piece.size)))
            pitch = float(np.argmax(spectrum)) * rate / piece.size
            second = round((pitch - beep_pitch(0)) / (beep_pitch(1) - beep_pitch(0)))
            if second >= 0 and abs(pitch - beep_pitch(second)) < 25:
                found.append((start / rate, second))
        position = start + int(rate * BEEP_SECONDS * 2)
    return found


def check_bits(index: int) -> int:
    """Changes with any one wrong cell, and is not 0 for the all-black frame nor 15 for the all-white one."""
    return (sum((index >> shift) & 0xF for shift in range(0, INDEX_BITS, 4)) + 5) & 0xF


def cells(index: int) -> list[int]:
    """The cells of frame `index`, 1 for white."""
    value = index << 4 | check_bits(index)
    return [value >> (COLUMNS * ROWS - 1 - bit) & 1 for bit in range(COLUMNS * ROWS)]


def index_of(bits: list[int]) -> int | None:
    value = 0
    for bit in bits:
        value = value << 1 | bit
    index = value >> 4
    return index if check_bits(index) == value & 0xF else None


def frame_at(seconds: float, frames: int = FRAMES) -> int:
    """The frame shown at `seconds` into a video of `frames` frames."""
    return min(int(seconds * FPS + 1e-6), frames - 1)


def read(image: Image.Image | Path | np.ndarray, box: Box) -> int | None:
    """The index of the frame shown in `box`, the video's content box in `image` as (left, top, right, bottom)
    pixels, or None if the cells there hold no valid code or lie outside the image. Only the middle of each cell
    counts, so the box may be off by a quarter of a cell. An array is an RGB image."""
    if isinstance(image, Path):
        image = Image.open(image)
    rgb = image if isinstance(image, np.ndarray) else np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    left, top, right, bottom = box
    cell_width = (right - left) / COLUMNS
    cell_height = (bottom - top) * CELL_HEIGHT
    bits = []
    for row in range(ROWS):
        for column in range(COLUMNS):
            y0, y1 = round(top + (row + 0.25) * cell_height), round(top + (row + 0.75) * cell_height)
            x0, x1 = round(left + (column + 0.25) * cell_width), round(left + (column + 0.75) * cell_width)
            if not (0 <= y0 < y1 <= height and 0 <= x0 < x1 <= width):
                return None
            red, green, blue = rgb[y0:y1, x0:x1, :3].reshape(-1, 3).mean(axis=0, dtype=np.float64)
            # The weights and arithmetic of the page's decoder.
            mean = 0.299 * red + 0.587 * green + 0.114 * blue
            if mean < DARK:
                bits.append(0)
            elif mean > LIGHT:
                bits.append(1)
            else:
                return None
    return index_of(bits)


def recorded_frames(recording: Path, box: Box, screen_width: float) -> list[tuple[float, int | None]]:
    """(milliseconds into the recording, frame index or None) of each frame of a screen recording, read in `box`,
    screen pixels of a screen `screen_width` pixels wide, which recorders often scale down."""
    import cv2

    capture = cv2.VideoCapture(str(recording))
    frames = []
    try:
        while True:
            ok, image = capture.read()
            if not ok:
                break
            scale = image.shape[1] / screen_width
            scaled = (box[0] * scale, box[1] * scale, box[2] * scale, box[3] * scale)
            frames.append((capture.get(cv2.CAP_PROP_POS_MSEC), read(image[:, :, ::-1], scaled)))
    finally:
        capture.release()
    return frames


def playback_metrics(shown: list[tuple[float, int | None]]) -> dict[str, float | int]:
    """How smoothly the frames of a screen recording, (milliseconds, frame index or None) as `recorded_frames` gives
    them, played the video: from the first frame that the next one follows to the last one that follows another.

    `dropped`: frames between the first and the last that the screen never showed. `longest_hold_ms`: the longest any
    frame after the first, which may have waited for playback to start, stayed on screen; `1000 / FPS` when smooth.
    `rate`: frames per second from the second frame to the last. `backwards`: changes to an earlier frame, up to the
    end of the recording. `unreadable`: recorded frames after the first frame's that held no valid code, e.g. a frame
    drawn half. A playback that freezes shows as a `last` frame short of where it should be."""
    runs: list[list[float]] = []
    unreadable_at: list[float] = []
    for time, index in shown:
        if index is None:
            unreadable_at.append(time)
        elif not runs or runs[-1][0] != index:
            runs.append([index, time])
    starts = [i for i in range(len(runs) - 1) if runs[i + 1][0] > runs[i][0]]
    if not starts:
        return {"shown": len(runs), "expected": 0, "dropped": 0, "longest_hold_ms": 0, "backwards": 0, "unreadable": 0}
    first, last = starts[0], starts[-1] + 1
    playing = runs[first : last + 1]
    holds = [b[1] - a[1] for a, b in zip(playing[1:], playing[2:], strict=False)]
    expected = int(playing[-1][0] - playing[0][0]) + 1
    shown = len({index for index, _ in playing})
    started, ended = playing[1][1], playing[-1][1]
    after = runs[first:]
    return {
        "first": int(playing[0][0]),
        "last": int(playing[-1][0]),
        "shown": shown,
        "expected": expected,
        "dropped": expected - shown,
        "longest_hold_ms": round(max(holds, default=0), 1),
        "rate": round((playing[-1][0] - playing[1][0]) * 1000 / (ended - started), 2) if ended > started else 0,
        "backwards": sum(b[0] < a[0] for a, b in zip(after, after[1:], strict=False)),
        "unreadable": sum(started <= t <= ended for t in unreadable_at),
        "duration_ms": round(ended - started, 1),
    }


def recorded_sound(recording: Path) -> tuple[np.ndarray, int, float]:
    """The sound track of a recording as mono float samples, their rate, and when it starts in the recording in
    seconds; no samples if it has none."""
    import av

    with av.open(str(recording)) as container:
        if not container.streams.audio:
            return np.zeros(0, dtype=np.float32), 0, 0.0
        stream = container.streams.audio[0]
        rate = stream.codec_context.sample_rate
        start = float(stream.start_time * stream.time_base) if stream.start_time is not None else 0.0
        resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
        pieces = [
            out.to_ndarray().reshape(-1) for frame in container.decode(stream) for out in resampler.resample(frame)
        ]
    return (np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)), rate, start


def av_offsets(recording: Path, box: Box, screen_width: float) -> list[tuple[int, float]]:
    """(second, milliseconds) of how much later the beep that starts each second of a video with sound is heard in a
    screen recording than the frame that starts it is first shown; negative when the sound comes first. Leaves out
    the first second, whose frame shows before playback starts."""
    shown: dict[int, float] = {}
    for time, index in recorded_frames(recording, box, screen_width):
        if index is not None:
            shown.setdefault(index, time)
    samples, rate, start = recorded_sound(recording)
    return [
        (second, round((time + start) * 1000 - shown[second * FPS], 1))
        for time, second in (beeps(samples, rate) if rate else [])
        if second > 0 and second * FPS in shown
    ]
