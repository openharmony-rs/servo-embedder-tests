import re

import pytest

from servo_embedder_tests import recording
from servo_embedder_tests.errors import ScenarioError
from servo_embedder_tests.platform.ohos import WindowInfo
from servo_embedder_tests.recording import PREVIEW_WINDOWS, ScreenRecorder

NOW = "20261214120000"
DISPLAY = "SVID_20261214_120001_1.mp4"


class FakeDevice:
    """The screen recorder and the gallery as `aa`, `mediatool` and the window manager show them."""

    def __init__(self, gallery=None, toggles_ignored=0, preview=True, starts=1):
        # VID name -> display name
        self.gallery = dict(gallery or {})
        self.toggles_ignored = toggles_ignored
        self.preview = preview
        self.starts = starts
        self.recording = False
        self.preview_polls = 0
        self.toggles = 0

    def device_class(self):
        return "harmonyos"

    def is_installed(self, bundle):
        return True

    def windows(self):
        if self.preview_polls:
            self.preview_polls -= 1
            return [WindowInfo(name, 1, 1, 1, (0, 0, 1, 1)) for name in PREVIEW_WINDOWS], None
        return [], None

    def shell(self, command, timeout=60):
        if command.startswith("aa start"):
            self.toggles += 1
            if self.toggles_ignored:
                self.toggles_ignored -= 1
            elif self.recording:
                self.recording = False
                self.preview_polls = 2 if self.preview else 0
            else:
                self.recording = True
                for _ in range(self.starts):
                    self.gallery[f"VID_17972{len(self.gallery):05d}_0{len(self.gallery)}"] = DISPLAY
            return "start ability successfully."
        if command.startswith("date"):
            return NOW + "\n"
        if m := re.fullmatch(r"mediatool query (\S+) -u", command):
            uris = [f'uri "file://media/Photo/9/{name}/{d}"' for name, d in self.gallery.items() if d == m[1]]
            return f"find {len(uris)} result " + " ".join(uris)
        if "mediatool recv" in command:
            return ""
        if m := re.match(r"mediatool delete '?file://media/Photo/\d+/(\S+?)/", command):
            del self.gallery[m[1]]
            return "[SUCCESS] delete success."
        raise AssertionError(f"unexpected command {command}")

    def hdc(self, *args, timeout=60):
        if args[:2] == ("file", "recv"):
            with open(args[3], "wb") as f:
                f.write(b"mp4")


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(recording, "TOGGLE_GAP", 0)
    monkeypatch.setattr(recording, "STATE_TIMEOUT", 0.5)
    monkeypatch.setattr(recording, "PREVIEW_TIMEOUT", 0.5)


def test_records_copies_and_deletes(tmp_path):
    device = FakeDevice()
    with ScreenRecorder(device).record(tmp_path / "r.mp4"):
        assert device.recording
    assert (tmp_path / "r.mp4").read_bytes() == b"mp4"
    assert not device.recording and device.gallery == {} and device.toggles == 2


def test_stops_and_deletes_when_the_block_fails(tmp_path):
    device = FakeDevice()
    with pytest.raises(KeyError), ScreenRecorder(device).record(tmp_path / "r.mp4"):
        raise KeyError("test failed")
    assert not device.recording and device.gallery == {}


def test_leaves_recordings_that_were_there_before(tmp_path):
    device = FakeDevice(gallery={"VID_1797100000_001": DISPLAY})
    with ScreenRecorder(device).record(tmp_path / "r.mp4"):
        pass
    assert list(device.gallery) == ["VID_1797100000_001"]


def test_waits_for_an_earlier_recordings_preview(tmp_path):
    device = FakeDevice()
    device.preview_polls = 2
    with ScreenRecorder(device).record(tmp_path / "r.mp4"):
        assert device.preview_polls == 0
    assert device.gallery == {}


def test_does_not_toggle_again_when_the_start_was_ignored(tmp_path):
    device = FakeDevice(toggles_ignored=1)
    with pytest.raises(ScenarioError, match="did not start"), ScreenRecorder(device).record(tmp_path / "r.mp4"):
        pass
    assert not device.recording and device.toggles == 1


def test_says_when_it_cannot_tell_that_the_recorder_stopped(tmp_path):
    device = FakeDevice(preview=False)
    with pytest.raises(ScenarioError, match="may still record"), ScreenRecorder(device).record(tmp_path / "r.mp4"):
        pass
    assert device.toggles == 2


def test_stops_and_leaves_several_recordings_it_cannot_tell_apart(tmp_path):
    device = FakeDevice(starts=2)
    with pytest.raises(ScenarioError, match="Several"), ScreenRecorder(device).record(tmp_path / "r.mp4"):
        pass
    assert not device.recording and len(device.gallery) == 2
