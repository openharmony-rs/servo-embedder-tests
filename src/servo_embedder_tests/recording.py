"""Screen recordings with HarmonyOS's system screen recorder, which starts and stops without a dialog.

Each `aa start` of the recorder's extension toggles it, and it ignores a toggle within about a second of the last. A
recording is in the gallery from its start as `VID_<n>_<seq>.mp4`, shown as `SVID_<local start time>_1.mp4`, with
variable frame rate: a frame for each change of the screen. When the recorder stops, it shows a preview of the
recording for a few seconds (`PREVIEW_WINDOWS`), which would take taps meant for the page.

`ScreenRecorder.record` confirms each toggle took effect rather than toggling again, copies the recording out and
deletes it from the gallery, also when the block fails.
"""

from __future__ import annotations

import contextlib
import re
import shlex
import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

from .errors import ScenarioError, ScenarioTimeout
from .oracles import wait_until
from .platform import OhosDevice
from .platform.ohos import DEVICE_TMP

BUNDLE = "com.huawei.hmos.screenrecorder"
ABILITY = "com.huawei.hmos.screenrecorder.ServiceExtAbility"
PREVIEW_WINDOWS = ("ScreenRecorderSubWin", "PreviewWindow0")
# How long after the request the start time in the recording's name may be.
NAME_SECONDS = 5
# Seconds between toggles, so that the recorder doesn't ignore one.
TOGGLE_GAP = 2.0
# Seconds for a toggle to show, and for the preview to go away.
STATE_TIMEOUT = 5
PREVIEW_TIMEOUT = 15


class ScreenRecorder:
    def __init__(self, device: OhosDevice) -> None:
        self.device = device
        self._last_toggle = 0.0

    def available(self) -> bool:
        return self.device.device_class() == "harmonyos" and self.device.is_installed(BUNDLE)

    def _toggle(self) -> None:
        time.sleep(max(0.0, self._last_toggle + TOGGLE_GAP - time.monotonic()))
        output = self.device.shell(f"aa start -b {BUNDLE} -a {ABILITY}")
        self._last_toggle = time.monotonic()
        if "successfully" not in output:
            raise ScenarioError(f"Could not toggle the screen recorder: {output.strip()}")

    def _previewing(self) -> bool:
        return any(window.name in PREVIEW_WINDOWS for window in self.device.windows()[0])

    def _recordings_since(self, started: datetime) -> set[str]:
        """The gallery URIs of the recordings started in the `NAME_SECONDS` from `started`."""
        uris = set()
        for offset in range(NAME_SECONDS + 1):
            display = f"SVID_{started + timedelta(seconds=offset):%Y%m%d_%H%M%S}_1.mp4"
            output = self.device.shell(f"mediatool query {display} -u", timeout=15)
            uris.update(re.findall(r'"(file://media/[^"]+)"', output))
        return uris

    def _stop_and_collect(self, uri: str, dest: Path) -> None:
        self._toggle()
        try:
            wait_until(self._previewing, timeout=STATE_TIMEOUT, message="the screen recorder to stop")
        except ScenarioTimeout:
            raise ScenarioError(
                f"The screen recorder did not show that it stopped; it may still record {uri}"
            ) from None
        wait_until(lambda: not self._previewing(), timeout=PREVIEW_TIMEOUT, message="the recording's preview to go")
        quoted = shlex.quote(uri)
        device_path = f"{DEVICE_TMP}/servo-embedder-tests-recording.mp4"
        try:
            self.device.shell(f"rm -f {device_path}; mediatool recv {quoted} {device_path}", timeout=60)
            dest.unlink(missing_ok=True)
            self.device.hdc("file", "recv", device_path, str(dest), timeout=120)
        finally:
            deleted = self.device.shell(f"mediatool delete {quoted}; rm -f {device_path}", timeout=15)
        if "success" not in deleted.lower():
            raise ScenarioError(f"Could not delete {uri} from the gallery: {deleted.strip()}")
        if not dest.is_file():
            raise ScenarioError(f"Could not copy the screen recording {uri}")

    @contextlib.contextmanager
    def record(self, dest: Path) -> Iterator[None]:
        """Records the screen into `dest` from before the block until after it."""
        wait_until(lambda: not self._previewing(), timeout=PREVIEW_TIMEOUT, message="an earlier recording's preview")
        started = datetime.strptime(self.device.shell("date +%Y%m%d%H%M%S").strip(), "%Y%m%d%H%M%S")
        before = self._recordings_since(started)
        self._toggle()
        try:
            uris = wait_until(
                lambda: self._recordings_since(started) - before, timeout=STATE_TIMEOUT, message="the recording"
            )
        except ScenarioTimeout:
            raise ScenarioError(
                "The screen recorder did not start; if it was recording already, this toggle stopped it"
            ) from None
        if len(uris) != 1:
            self._toggle()
            raise ScenarioError(f"Several recordings started at once; stopped, left in the gallery: {sorted(uris)}")
        uri = uris.pop()
        try:
            yield
        except BaseException as error:
            try:
                self._stop_and_collect(uri, dest)
            except Exception as cleanup:
                error.add_note(f"Stopping and removing the screen recording failed too: {cleanup}")
            raise
        self._stop_and_collect(uri, dest)
