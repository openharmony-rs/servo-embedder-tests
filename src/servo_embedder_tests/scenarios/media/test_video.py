"""Video playback with the platform's media backend: that playback starts, keeps time, seeks, pauses, ends and loops,
and that its frames reach the screen.

The test video (`pages/media/frames.mp4`, made by `scripts/make_frame_video.py`) shows its frame index as black and
white cells, so each test can tell which frame the page draws (`page_frame`, through a canvas) and which one the screen
shows (`screen_frame`, from a screenshot: of the display on devices, of servoshell's rendering on desktop). WPT covers
the media element's API; these tests cover what only a running embedder shows.
"""

import json
import re
import statistics
import time

import pytest
from selenium.common.exceptions import JavascriptException

from servo_embedder_tests.oracles import wait_until
from servo_embedder_tests.recording import ScreenRecorder
from servo_embedder_tests.video_frames import (
    FPS,
    FRAMES,
    SIZES,
    SOUND,
    VIDEO,
    av_offsets,
    beeps,
    frame_at,
    playback_metrics,
    recorded_frames,
    recorded_sound,
)

from .video_page import VideoPage, arkweb_av_offsets

# How far, in frames, the frame drawn may be from the one `currentTime` names, which media backends update less often.
TIME_TOLERANCE = FPS // 2
# How long to watch a paused video for frames that shouldn't come, and to leave the app in the background.
HOLD_SECONDS = 1.5
# The longest the drawn frame may stay the same while playing; servoshell shows 61 to 65 ms with the page's sampling.
MAX_STALL_MS = 200
# How close to the end and the start, in frames, the sampled frames must come when the video loops.
WRAP_SLACK = 5
# How long to watch servoshell's memory while the video loops, the part of it to leave out as warm-up, and how fast
# the memory may grow over the rest: a frame of 640x360 kept per second is 0.9 MB/s.
MEMORY_SECONDS = 30
MEMORY_WARMUP_SECONDS = 5
MAX_GROWTH_MB_PER_S = 1.0
# Sound and picture in a screen recording: how much the delay of the sound after the picture may vary over the clip,
# and how much later or earlier than in ArkWeb's playback the sound may come (ITU-R BT.1359's detectability
# thresholds). The recorder itself delays the sound by about 260 ms on a HarmonyOS phone, so the delay alone says
# little.
MAX_SYNC_SPREAD_MS = 45
SYNC_RANGE_MS = (-45, 125)
# Smooth enough, in a screen recording: frames of the video the screen never showed, and the longest any frame stayed.
# Recordings of servoshell on a HarmonyOS phone show holds of 33 to 51 ms and no dropped frames.
MAX_DROPPED = 0.05
MAX_HOLD_MS = 100


@pytest.fixture
def servo(request, shared_servo):
    return shared_servo.reuse(request.node)


@pytest.fixture
def video(servo, pages, artifacts):
    return VideoPage(servo, pages, artifacts)


def test_shows_the_first_frame_before_playing(video):
    video.open(until="loadeddata")
    assert video.page_frame() == 0
    assert video.wait_for_screen_frame(0, "loaded") == 0


def test_plays(video):
    video.open().play()
    state = video.wait_for_time(1.0)
    frame, current_time = video.js("[media.readFrame(), media.video.currentTime]")
    assert not state["paused"]
    assert frame is not None, "the page draws no frame of the video while it plays"
    assert abs(frame - frame_at(current_time)) <= TIME_TOLERANCE, f"frame {frame} drawn at {current_time:.3f} s"


def test_plays_at_normal_speed(video, artifacts):
    video.open().play()
    start = video.wait_for_time(0.5)["currentTime"]
    video.js("media.startSampling()")
    video.wait_for_time(start + 3)
    samples = video.js("media.stopSampling()")
    (artifacts / "samples.json").write_text(json.dumps(samples), encoding="utf-8")
    assert len(samples) >= FPS, f"only {len(samples)} animation frames in 3 s"
    frames = [(t, frame) for t, frame, _ in samples if frame is not None]
    assert len(frames) >= 0.9 * len(samples), f"{len(samples) - len(frames)} of {len(samples)} samples read no frame"
    backwards = [(a, b) for (_, a), (_, b) in zip(frames, frames[1:], strict=False) if b < a]
    assert not backwards, f"the drawn frame went back: {backwards[:5]}"
    changes = [t for (t, a), (_, b) in zip(frames, frames[1:], strict=False) if b != a]
    stall = max((b - a for a, b in zip(changes, changes[1:], strict=False)), default=float("inf"))
    assert stall <= MAX_STALL_MS, f"the drawn frame stayed the same for {stall:.0f} ms"
    (first_time, first), (last_time, last) = frames[0], frames[-1]
    rate = (last - first) / ((last_time - first_time) / 1000)
    assert 0.85 * FPS <= rate <= 1.15 * FPS, f"{rate:.1f} frames per second instead of {FPS}"


def test_frames_reach_the_screen(video):
    video.open().play()
    video.wait_for_time(0.5)
    first = video.screen_frame("first")
    video.wait_for_time(video.state()["currentTime"] + 1)
    second = video.screen_frame("second")
    assert first is not None, "the first screenshot shows no frame of the video"
    assert second is not None, "the second screenshot shows no frame of the video"
    assert second - first >= FPS // 2, f"the screen went from frame {first} to {second} in over a second"


@pytest.mark.parametrize("size", SIZES, ids=str)
def test_plays_at_size(video, size):
    video.open(size).play()
    state = video.wait_for_time(1.0)
    assert (state["videoWidth"], state["videoHeight"]) == (size.width, size.height), state
    assert video.page_frame() is not None, "the page draws no frame of the video"
    first = video.screen_frame("first")
    video.wait_for_time(video.state()["currentTime"] + 1)
    second = video.screen_frame("second")
    assert first is not None and second is not None, f"screenshots show frames {first} and {second}"
    assert second - first >= FPS // 2, f"the screen went from frame {first} to {second} in over a second"


@pytest.mark.parametrize("seconds", [3.0, 4.5], ids=["keyframe", "between-keyframes"])
def test_seek_shows_the_frame(video, seconds):
    video.open().seek(seconds)
    expected = frame_at(seconds)
    assert video.page_frame() == expected
    shown = video.wait_for_screen_frame(expected, "seeked")
    assert shown == expected, f"the screen shows frame {shown}, not {expected}"


def test_pause_holds_the_frame(video):
    video.open().play()
    video.wait_for_time(1.0)
    video.pause()
    paused_at = video.state()["currentTime"]
    page = video.page_frame()
    screen = video.wait_for_screen_frame(page, "paused") if page is not None else None
    time.sleep(HOLD_SECONDS)
    state = video.state()
    assert state["paused"] and state["currentTime"] == paused_at
    assert page is not None, "the page draws no frame of the paused video"
    assert screen == page, f"the screen shows frame {screen}, the page draws {page}"
    assert video.page_frame() == page
    assert video.screen_frame("paused-later") == page


def test_paused_time_matches_the_frame(video):
    video.open().play()
    video.wait_for_time(1.0)
    video.pause()
    frame, current_time = video.js("[media.readFrame(), media.video.currentTime]")
    assert frame is not None and abs(frame - frame_at(current_time)) <= 1, (
        f"frame {frame} shown at {current_time:.3f} s"
    )


def test_ends_on_the_last_frame(video):
    video.open().seek(9.0)
    video.play()
    video.wait_for_event("ended", timeout=10)
    page, screen = video.page_frame(), video.wait_for_screen_frame(FRAMES - 1, "ended")
    state = video.state()
    assert (page, screen) == (FRAMES - 1, FRAMES - 1), f"the page draws frame {page}, the screen shows {screen}"
    assert state["ended"] and state["paused"], json.dumps({"state": state, "events": video.events()})


def test_loops(video):
    video.open(loop=True).seek(9.0)
    video.js("media.startSampling()")
    video.play()

    def wrapped():
        frames = [frame for _, frame, _ in video.js("media.samples") if frame is not None]
        return any(a >= FRAMES - 1 - WRAP_SLACK and b <= WRAP_SLACK for a, b in zip(frames, frames[1:], strict=False))

    wait_until(wrapped, timeout=8, message="the drawn frame to go from the end back to the start")
    video.wait_for_time(0.5)
    video.js("media.stopSampling()")
    assert "ended" not in video.events()
    assert not video.state()["paused"]
    frame = video.screen_frame("looped")
    assert frame is not None and frame < 3 * FPS, f"the screen shows frame {frame} after looping"


@pytest.mark.platform("ohos")
def test_plays_after_the_app_returns_from_the_background(video, servo, device, artifacts):
    video.open().play()
    left_at = video.wait_for_time(1.0)["currentTime"]
    app = servo.app
    device.key("Home")
    wait_until(lambda: not device.has_focus(app.pid), message="servoshell to go to the background")
    time.sleep(HOLD_SECONDS)
    device.shell(f"aa start -a {app.ability} -b {app.bundle}")
    wait_until(lambda: device.has_focus(app.pid), message="servoshell to come back")
    state = video.state()
    (artifacts / "state-on-return.json").write_text(json.dumps(state), encoding="utf-8")
    assert state["currentTime"] >= left_at, f"playback went back from {left_at:.3f} s to {state['currentTime']:.3f} s"
    if state["paused"]:
        video.play()
    video.wait_for_time(video.state()["currentTime"] + 0.5)
    first = video.screen_frame("back-first")
    video.wait_for_time(video.state()["currentTime"] + 1)
    second = video.screen_frame("back-second")
    assert first is not None and second is not None, f"screenshots show frames {first} and {second}"
    assert first >= frame_at(left_at), f"the screen shows frame {first}, before frame {frame_at(left_at)} it had left"
    assert second - first >= FPS // 2, f"the screen went from frame {first} to {second} in over a second"


@pytest.mark.platform("ohos")
@pytest.mark.parametrize("size", [VIDEO, SIZES[-1]], ids=str)
def test_plays_smoothly_on_screen(video, device, artifacts, size):
    recorder = ScreenRecorder(device)
    if not recorder.available():
        pytest.skip("needs the HarmonyOS screen recorder")
    video.open(size)
    recording = artifacts / "recording.mp4"
    with recorder.record(recording):
        video.play()
        box = video.screen_box()
        stopped_at = video.wait_for_time(4.0)["currentTime"]
    frames = recorded_frames(recording, box, device.screen_size()[0])
    metrics = playback_metrics(frames)
    (artifacts / "recording.json").write_text(json.dumps({"metrics": metrics, "frames": frames}), encoding="utf-8")
    assert metrics["expected"] >= 2 * FPS, f"the recording shows no playback: {metrics}"
    assert metrics["last"] >= frame_at(stopped_at) - FPS // 2, f"the screen stopped short of {stopped_at} s: {metrics}"
    assert 0.85 * FPS <= metrics["rate"] <= 1.15 * FPS, metrics
    assert metrics["backwards"] == 0, metrics
    assert metrics["dropped"] <= MAX_DROPPED * metrics["expected"], metrics
    assert metrics["longest_hold_ms"] <= MAX_HOLD_MS, metrics


@pytest.mark.parametrize("size", [VIDEO, SIZES[-1]], ids=str)
def test_memory_stays_flat_while_playing(video, servo, artifacts, size):
    if servo.app.resident_size() is None:
        pytest.skip("can't read servoshell's resident memory here")
    video.open(size, loop=True).play()
    readings = []
    start = time.monotonic()
    while (elapsed := time.monotonic() - start) < MEMORY_SECONDS:
        resident = servo.app.resident_size()
        readings.append((round(elapsed, 2), resident and resident / 2**20, video.page_frame()))
        time.sleep(1)
    (artifacts / "memory.json").write_text(json.dumps(readings), encoding="utf-8")
    frames = [frame for _, _, frame in readings]
    assert sum(frame is not None for frame in frames) >= 0.9 * len(frames), f"the page drew no frame: {frames}"
    assert len(set(frames) - {None}) >= len(frames) // 2, f"the drawn frame hardly changed: {frames}"
    points = [(t, mb) for t, mb, _ in readings if t >= MEMORY_WARMUP_SECONDS and mb is not None]
    mean_t = sum(t for t, _ in points) / len(points)
    mean_mb = sum(mb for _, mb in points) / len(points)
    slope = sum((t - mean_t) * (mb - mean_mb) for t, mb in points) / sum((t - mean_t) ** 2 for t, _ in points)
    growth = f"{slope:.2f} MB/s, {points[0][1]:.0f} → {points[-1][1]:.0f} MB"
    assert slope <= MAX_GROWTH_MB_PER_S, f"servoshell's memory grows while the video plays: {growth}"


def _covers_viewport(layout: dict) -> bool:
    edges = (
        layout["left"],
        layout["top"],
        layout["right"] - layout["innerWidth"],
        layout["bottom"] - layout["innerHeight"],
    )
    return all(abs(edge) <= 1 for edge in edges)


def _screen_advances(video: VideoPage, name: str) -> None:
    first = video.screen_frame(f"{name}-first")
    video.wait_for_time(video.state()["currentTime"] + 1)
    second = video.screen_frame(f"{name}-second")
    assert first is not None and second is not None, f"screenshots show frames {first} and {second}"
    assert second - first >= FPS // 2, f"the screen went from frame {first} to {second} in over a second"


def test_fullscreen_fills_the_display(video, artifacts):
    video.open().play()
    entered = video.enter_fullscreen()
    assert entered["fullscreen"], f"fullscreenchange, but the video isn't fullscreen: {entered}"
    layout = video.js("media.layout()")
    assert _covers_viewport(layout), f"the fullscreen video doesn't cover the viewport: {layout}"
    _screen_advances(video, "fullscreen")
    if video.device is not None:
        webview = video.device.dump_layout(artifacts / "fullscreen-layout.json").webview()
        width, height = video.device.screen_size()
        bounds = webview.bounds if webview else None
        assert bounds == (0, 0, width, height), f"the web view covers {bounds} of the {width}x{height} display"


def test_leaving_fullscreen_restores_the_page(video):
    video.open().play()
    before = video.js("media.layout()")
    origin = video.origin() if video.device is not None else None
    video.enter_fullscreen()
    left = video.exit_fullscreen()
    assert not left["fullscreen"], f"still fullscreen after exitFullscreen: {left}"
    assert video.js("media.layout()") == before
    if origin is not None:
        assert video.origin(refresh=True) == origin, "the web view didn't go back to where it was"
    _screen_advances(video, "after-fullscreen")


@pytest.mark.platform("ohos")
def test_back_leaves_fullscreen(video, servo, device):
    video.open().play()
    url = video.driver.current_url
    video.enter_fullscreen()
    since = video.event_count()
    device.key("Back")
    try:
        left = video.wait_for_event("fullscreenchange", since=since, timeout=5)
    except JavascriptException:
        pytest.fail(f"Back left the page for {video.driver.current_url} instead of leaving fullscreen")
    assert not left["fullscreen"], f"still fullscreen after Back: {left}"
    assert device.has_focus(servo.app.pid), "Back closed servoshell instead of leaving fullscreen"
    assert video.driver.current_url == url, "Back left the page instead of leaving fullscreen"


def _playback_streams(device, pid: int) -> list[str]:
    """The system's audio playback streams of the app with the process `pid`, as `hidumper` describes them. On
    OpenHarmony the media service plays the stream, so it has the app's user id but the service's process id."""
    uid = re.search(r"Uid:\s+(\d+)", device.shell(f"grep Uid /proc/{pid}/status"))
    owner = rf"Process Id: {pid}\b" + (rf"|User Id: {uid.group(1)}\b" if uid else "")
    dump = device.shell("hidumper -s AudioDistributed -a '-p'")
    return [block for block in re.split(r"\n\s*Stream \d+\n", dump) if re.search(owner, block)]


def test_plays_sound(video, servo):
    video.open(SOUND).play()
    video.wait_for_time(1.0)
    if video.device is not None:
        streams = _playback_streams(video.device, servo.app.pid)
        assert any("Status: RUNNING" in stream for stream in streams), f"servoshell plays no sound: {streams}"
    _screen_advances(video, "sound")


@pytest.mark.platform("ohos")
def test_sound_stays_in_sync(video, device, pages, artifacts, request):
    recorder = ScreenRecorder(device)
    if not recorder.available():
        pytest.skip("needs the HarmonyOS screen recorder")
    video.open(SOUND)
    with recorder.record(artifacts / "recording.mp4"):
        video.play()
        box = video.screen_box()
        video.wait_for_time(7.0)
    offsets = av_offsets(artifacts / "recording.mp4", box, device.screen_size()[0])
    result = {"servoshell": offsets}
    try:
        assert len(offsets) >= 5, f"the recording has the sound of only {len(offsets)} of the seconds: {offsets}"
        delays = sorted(delay for _, delay in offsets)
        assert delays[-1] - delays[0] <= MAX_SYNC_SPREAD_MS, f"the sound drifts against the picture: {offsets}"
        viewer = request.config.getoption("arkweb_viewer")
        if viewer:
            reference = arkweb_av_offsets(
                device,
                pages,
                viewer,
                request.config.getoption("arkweb_viewer_ability"),
                video.js("devicePixelRatio"),
                artifacts / "arkweb.mp4",
            )
            result["arkweb"] = reference
            assert reference, "no beeps found in ArkWeb's recording"
            relative = statistics.median(delays) - statistics.median(delay for _, delay in reference)
            assert SYNC_RANGE_MS[0] <= relative <= SYNC_RANGE_MS[1], f"the sound comes {relative:+.0f} ms off ArkWeb's"
    finally:
        (artifacts / "sync.json").write_text(json.dumps(result), encoding="utf-8")


@pytest.mark.platform("ohos")
def test_muted_video_is_silent(video, device, artifacts):
    recorder = ScreenRecorder(device)
    if not recorder.available():
        pytest.skip("needs the HarmonyOS screen recorder")
    video.open(SOUND, muted=True)
    with recorder.record(artifacts / "recording.mp4"):
        video.play()
        video.wait_for_time(3.5)
    samples, rate, _ = recorded_sound(artifacts / "recording.mp4")
    heard = beeps(samples, rate) if rate else []
    assert not heard, f"the muted video played the beeps of seconds {[second for _, second in heard]}"
