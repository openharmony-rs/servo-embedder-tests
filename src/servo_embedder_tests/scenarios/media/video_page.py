"""`pages/media/video.html` driven over WebDriver: playback state, and the frame of the test video that the page draws
and that the screen shows."""

from __future__ import annotations

import io
import time
from pathlib import Path

from PIL import Image
from selenium.webdriver.common.by import By

from servo_embedder_tests import video_frames
from servo_embedder_tests.errors import ScenarioTimeout
from servo_embedder_tests.oracles import wait_until
from servo_embedder_tests.pages import PageServer
from servo_embedder_tests.platform import OhosDevice
from servo_embedder_tests.touch import tap_element, webview_origin


class VideoPage:
    def __init__(self, servo, pages: PageServer, artifacts: Path) -> None:
        self.servo = servo
        self.driver = servo.driver
        self.platform = servo.platform
        self.pages = pages
        self.artifacts = artifacts
        self._origin: tuple[int, int] | None = None

    @property
    def device(self) -> OhosDevice | None:
        return self.platform if isinstance(self.platform, OhosDevice) else None

    def open(
        self, video: video_frames.Video = video_frames.VIDEO, loop: bool = False, until: str = "loadedmetadata"
    ) -> VideoPage:
        """Loads the page with `video` and waits for its event `until`; by default only for its metadata, as `preload`
        is a hint a browser may ignore."""
        self.driver.get(self.pages.url(f"media/video.html?src={video.name}" + ("&loop" if loop else "")))
        self.wait_for_event(until, timeout=30)
        return self

    def js(self, expression: str, *args: object):
        return self.driver.execute_script(f"return {expression}", *args)

    def state(self) -> dict:
        return self.js("media.state()")

    def events(self, since: int = 0) -> list[str]:
        return [entry["name"] for entry in self.js("media.log")[since:]]

    def event_count(self) -> int:
        return self.js("media.log.length")

    def wait_for_event(self, name: str, timeout: float = 15, since: int = 0) -> dict:
        try:
            return wait_until(
                lambda: next((e for e in self.js("media.log")[since:] if e["name"] == name), None),
                timeout=timeout,
                message=f"the video's {name} event",
            )
        except ScenarioTimeout as error:
            raise ScenarioTimeout(f"{error}; events: {self.events(since)}; state: {self.state()}") from None

    def wait_for_time(self, seconds: float, timeout: float = 15) -> dict:
        """Waits until playback reaches `seconds`."""
        try:
            return wait_until(
                lambda: (state := self.state())["currentTime"] >= seconds and state,
                timeout=timeout,
                message=f"playback to reach {seconds:.2f} s",
            )
        except ScenarioTimeout as error:
            raise ScenarioTimeout(f"{error}; events: {self.events()}; state: {self.state()}") from None

    def press(self, button_id: str) -> None:
        """Presses one of the page's buttons, tapped through the OS on devices, which counts as user activation."""
        button = self.driver.find_element(By.ID, button_id)
        if self.device is not None:
            tap_element(self.device, self.driver, button, self.origin())
        else:
            button.click()

    def play(self) -> dict:
        """Starts playback with the page's Play button and waits for `playing`."""
        since = self.event_count()
        self.press("play")
        return self.wait_for_event("playing", since=since)

    def enter_fullscreen(self) -> dict:
        """Makes the video fullscreen with the page's button and waits for `fullscreenchange`."""
        since = self.event_count()
        self.press("fullscreen")
        self._origin = None
        return self.wait_for_event("fullscreenchange", since=since)

    def exit_fullscreen(self) -> dict:
        since = self.event_count()
        self.js("document.exitFullscreen()")
        self._origin = None
        return self.wait_for_event("fullscreenchange", since=since)

    def pause(self) -> dict:
        since = self.event_count()
        self.js("media.video.pause()")
        return self.wait_for_event("pause", since=since)

    def seek(self, seconds: float) -> dict:
        since = self.event_count()
        self.driver.execute_script("media.video.currentTime = arguments[0]", seconds)
        return self.wait_for_event("seeked", since=since)

    def page_frame(self) -> int | None:
        """The frame the page draws from the video into a canvas."""
        return self.js("media.readFrame()")

    def origin(self, refresh: bool = False) -> tuple[int, int]:
        """The web view's top left corner on the screen, which moves when servoshell shows or hides its toolbar."""
        assert self.device is not None
        if self._origin is None or refresh:
            self._origin = webview_origin(self.device)
        return self._origin

    def screen_box(self, scale: float | None = None) -> video_frames.Box:
        """The video's box in screen pixels; on desktop, in pixels of a screenshot `scale` times the viewport."""
        geometry = self.js("media.geometry()")
        if self.device is not None:
            left, top = self.origin()
            scale = geometry["dpr"]
        else:
            left = top = 0
            scale = scale or geometry["dpr"]
        return (
            left + geometry["left"] * scale,
            top + geometry["top"] * scale,
            left + geometry["right"] * scale,
            top + geometry["bottom"] * scale,
        )

    def screen_frame(self, name: str) -> int | None:
        """The frame in the video's box on a screenshot, kept as `name` in the artifacts: on devices of the display,
        on desktop of servoshell's rendering."""
        if self.device is not None:
            image = Image.open(self.device.screenshot(self.artifacts / f"{name}.jpeg"))
            return video_frames.read(image, self.screen_box())
        png = self.driver.get_screenshot_as_png()
        (self.artifacts / f"{name}.png").write_bytes(png)
        image = Image.open(io.BytesIO(png))
        return video_frames.read(image, self.screen_box(image.width / self.js("innerWidth")))

    def wait_for_screen_frame(self, expected: int, name: str, timeout: float = 5) -> int | None:
        """Takes screenshots until one shows frame `expected`, since the display can lag the page by a frame or two;
        returns the frame the last one shows."""
        deadline = time.monotonic() + timeout
        shown = self.screen_frame(name)
        while shown != expected and time.monotonic() < deadline:
            shown = self.screen_frame(name)
        return shown
