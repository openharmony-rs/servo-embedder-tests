"""What the web view app scenarios do: open each tab and drag its page up and back down, open a page from a tab,
drag it, and go back, and come back to the home tab from each other tab and drag its page again. The apps, their tabs
and visits are defined in TOML files (see `load`).

The checks are coarse: the page shows, isn't blank, moves the way it was dragged and comes back, and nothing crashes.
Each step in a test's steps.json says what its screenshot should show, for a reviewer to check the rest, and steps the
checks couldn't judge say why under "review".
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from servo_embedder_tests import screenshots
from servo_embedder_tests.errors import skip_unprepared
from servo_embedder_tests.platform import OhosDevice
from servo_embedder_tests.webview_app import Capture, Point, Screen, WebViewApp

# Drags move a third of the page's height, ~800 px on a phone, so a scrolled page still shows two thirds of what it
# showed before.
DRAG = 1 / 3
# The drag back is shorter, so that it doesn't pull past the top, which reloads some pages.
DRAG_BACK = DRAG * 3 / 4
# A page moves by at most this times the drag distance; more would be a fling.
MAX_SHIFT = 1.25
# Screen pixels a page that scrolls must move per drag; the shortest page seen moves ~500.
MIN_SCROLL = 200
# Luminance difference (0-255) a page that doesn't scroll may show after a drag.
MAX_UNCHANGED = 3
# Luminance difference under which a page counts as unchanged between leaving it and coming back. Other pages differ
# by 30 or more.
MAX_BACK_DIFFERENCE = 10


@dataclass(frozen=True)
class Tab:
    # The test id.
    name: str
    label: str
    screen: Screen
    # Whether its page scrolls. A page that doesn't is only checked not to move; what it shows is for the reviewer.
    scrolls: bool = True
    # A page the tab may open in front of its own, which Back closes.
    interstitial: Screen | None = None
    # The login page the app opens instead of the tab's page when nobody is logged in: its tests then skip.
    login: Screen | None = None


@dataclass(frozen=True)
class Visit:
    """Opening `description`, the page `screen`, from `tab` by tapping `target`, after dragging the tab's page by
    `drag_first`."""

    name: str
    tab: Tab
    target: Point
    screen: Screen
    description: str
    drag_first: float = 0


@dataclass(frozen=True)
class App:
    # The test ids' prefix.
    name: str
    bundle: str
    # What it is called, e.g. in an app store.
    label: str
    home: Screen
    tabs: tuple[Tab, ...]
    visits: tuple[Visit, ...]
    # How to install it, for the message of tests skipped without it.
    install: str = "install it"
    # What to start it with: a page of the harness's page server (`start_page`) or a URL, passed as `-U`, and
    # `--ps` parameters.
    start_page: str | None = None
    start_url: str | None = None
    parameters: tuple[tuple[str, str], ...] = ()
    # The ability to start.
    ability: str = "EntryAbility"


def _screen(raw: dict[str, Any]) -> Screen:
    return Screen(
        raw.get("url"), raw.get("tab"), tuple(raw.get("texts", ())), raw.get("tab_bar"), raw.get("plain", False)
    )


def _app(raw: dict[str, Any], where: str) -> App:
    """The app `raw`, a table of a definitions file, describes; see `load`."""
    try:
        tabs = {
            tab["name"]: Tab(
                tab["name"],
                tab["label"],
                Screen(url=tab.get("url", ""), tab=tab["label"], plain=tab.get("plain", False)),
                tab.get("scrolls", True),
                _screen(tab["interstitial"]) if "interstitial" in tab else None,
                _screen(tab["login"]) if "login" in tab else None,
            )
            for tab in raw.get("tab", [])
        }
        visits = tuple(
            Visit(
                visit["name"],
                tabs[visit["tab"]],
                Point(*visit["target"]),
                _screen(visit["screen"]),
                visit["description"],
                visit.get("drag_first", 0),
            )
            for visit in raw.get("visit", [])
        )
        start = raw.get("start", {})
        return App(
            raw["name"],
            raw["bundle"],
            raw.get("label", raw["bundle"]),
            _screen(raw["home"]),
            tuple(tabs.values()),
            visits,
            raw.get("install", "install it"),
            start.get("page"),
            start.get("url"),
            tuple((str(key), str(value)) for key, value in start.get("parameters", {}).items()),
            start.get("ability", "EntryAbility"),
        )
    except (KeyError, TypeError) as error:
        raise ValueError(f"{where}: app {raw.get('name', '?')!r} lacks or misuses {error}") from None


def load(paths: Sequence[Path]) -> list[App]:
    """The apps defined in `paths`, TOML files or folders of them. Each `[[app]]` has `name`, `bundle`, `label`,
    `install`, `home` (a screen: `url`, `tab`, `texts`, `tab_bar`, `plain`), optionally `start` (`page` of the
    harness's page server or `url`, `parameters` and `ability`), `[[app.tab]]` tables (`name`, `label`, `url`,
    `scrolls`, `plain`, `interstitial`, `login`) and `[[app.visit]]` tables (`name`, `tab` by name, `target` [x, y],
    `screen`, `description`, `drag_first`)."""
    files = [file for path in paths for file in (sorted(path.glob("*.toml")) if path.is_dir() else [path])]
    apps: dict[str, App] = {}
    for file in files:
        with open(file, "rb") as f:
            for raw in tomllib.load(f).get("app", []):
                app = _app(raw, str(file))
                if app.name in apps:
                    raise ValueError(f"{file}: a second app named {app.name!r}")
                apps[app.name] = app
    return list(apps.values())


def launch(spec: App, device: OhosDevice, artifacts: Path, start_url: str | None = None) -> Iterator[WebViewApp]:
    if not device.is_installed(spec.bundle):
        skip_unprepared(f"{spec.bundle} is not installed: {spec.install}")
    app = WebViewApp(device, spec.bundle, artifacts, spec.ability, spec.label)
    try:
        try:
            app.start(spec.home, start_url or spec.start_url, spec.parameters)
        except Exception:
            app.save_failure()
            raise
        yield app
    finally:
        try:
            app.finish()
        finally:
            app.stop()


def check_tab(app: WebViewApp, tab: Tab) -> None:
    opened = open_tab(app, tab)
    distance = app.drag(DRAG)
    up = app.capture("dragged-up", tab.screen, _dragged(opened, "down", distance, tab.scrolls))
    check_moved(app, opened, up, -1 if tab.scrolls else 0, distance)
    distance = app.drag(-DRAG_BACK)
    down = app.capture("dragged-down", tab.screen, _dragged(up, "back up", distance, tab.scrolls))
    check_moved(app, up, down, 1 if tab.scrolls else 0, distance)
    app.check_running()
    app.check_crashes()


def check_visit(app: WebViewApp, visit: Visit) -> None:
    opened = open_tab(app, visit.tab)
    if visit.drag_first:
        distance = app.drag(visit.drag_first)
        expect = _dragged(opened, "down", distance, True)
    else:
        expect = f"{opened.name} again"
    before = app.capture("before", visit.tab.screen, expect)
    app.tap(visit.target)
    where = f"{before.name}'s page {visit.target.x:.0%} across and {visit.target.y:.0%} down"
    shown = app.capture("opened", visit.screen, f"{visit.description}, opened by tapping {where}")
    distance = app.drag(DRAG)
    up = app.capture("dragged-up", visit.screen, _dragged(shown, "down", distance, True))
    check_moved(app, shown, up, -1, distance)
    app.back()
    back = app.capture("back", visit.tab.screen, f"{before.name} again, as it was: Back closed {shown.name}")
    check_as_left(app, before, back, "after going back")
    app.check_running()
    app.check_crashes()


def home_tab(spec: App) -> Tab | None:
    """The tab the app starts on."""
    return next((tab for tab in spec.tabs if tab.label == spec.home.tab), None)


def check_return(app: WebViewApp, home: Tab, other: Tab) -> None:
    """Drags the home tab's page, opens `other` and drags its page, and comes back: the home tab's page must look as
    it was left and still scroll. Each tab has a web view of its own, and coming back must hand the input back to the
    home tab's."""
    opened = open_tab(app, home)
    distance = app.drag(DRAG)
    left = app.capture("dragged-up", home.screen, _dragged(opened, "down", distance, home.scrolls))
    check_moved(app, opened, left, -1 if home.scrolls else 0, distance)
    shown = open_tab(app, other)
    distance = app.drag(DRAG)
    up = app.capture(f"{other.name}-dragged-up", other.screen, _dragged(shown, "down", distance, other.scrolls))
    check_moved(app, shown, up, -1 if other.scrolls else 0, distance)
    back = open_tab(app, home, f"{home.name}-again", f"{left.name} again, as it was before the {other.label} tab")
    check_as_left(app, left, back, f"after coming back from the {other.label} tab")
    distance = app.drag(-DRAG_BACK)
    down = app.capture("dragged-down", home.screen, _dragged(back, "back up", distance, home.scrolls))
    check_moved(app, back, down, 1 if home.scrolls else 0, distance)
    app.check_running()
    app.check_crashes()


def open_tab(app: WebViewApp, tab: Tab, name: str | None = None, expect: str | None = None) -> Capture:
    app.tap_tab(tab.label)
    return app.capture(
        name or tab.name, tab.screen, expect or f"the {tab.label} tab's page", tab.interstitial, tab.login
    )


def check_as_left(app: WebViewApp, left: Capture, back: Capture, when: str) -> None:
    """Checks that the page shows in `back` as it was `left`. Parts that change by themselves, such as a carousel or a
    feed's suggestions, may differ, but the rest must be where it was: a page that was reloaded or lost its scroll
    position moved."""
    difference = screenshots.difference(left.screenshot, back.screenshot, back.box)
    shift: int | None = 0
    if difference >= MAX_BACK_DIFFERENCE:
        shift = screenshots.vertical_shift(left.screenshot, back.screenshot, back.box, back.box[3] - back.box[1])
    app.note(back, difference_to_before=round(difference, 1), shift_from_before=shift)
    how = "a different page" if shift is None else f"moved {shift} px"
    assert shift == 0, f"{back.name}: the page isn't as it was left {when} ({how}, difference {difference:.1f})"


def check_moved(app: WebViewApp, before: Capture, after: Capture, direction: int, distance: int) -> None:
    """Checks that the page moved up (direction -1), down (1) or not at all (0) from `before` to `after`, after a drag
    of `distance` pixels."""
    if direction == 0:
        difference = screenshots.difference(before.screenshot, after.screenshot, after.box)
        app.note(after, difference=round(difference, 1))
        assert difference < MAX_UNCHANGED, f"{after.name}: the page changed (difference {difference:.1f})"
        return
    shift = screenshots.vertical_shift(before.screenshot, after.screenshot, after.box, round(distance * MAX_SHIFT))
    if shift is None:
        # Live content, such as a feed that replaces its items, can change too much to tell; the reviewer can.
        app.note(after, shift=None, review="the content changed too much to tell from the pixels how far it moved")
        return
    app.note(after, shift=shift)
    expected = "up" if direction < 0 else "down"
    assert shift * direction >= MIN_SCROLL, f"{after.name}: the page did not scroll {expected} (moved {shift} px)"


def _dragged(before: Capture, way: str, distance: int, scrolls: bool) -> str:
    if not scrolls:
        return f"{before.name} unchanged: the page doesn't scroll"
    return f"{before.name} scrolled {way} by about {distance} px, or less where the page ends"
