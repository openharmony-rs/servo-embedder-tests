# Changelog

## Unreleased

- Web view app scenarios come back to the home tab from each other tab and drag it again; tabs can be `plain`.
- Web view app tabs can name a `login` page: their tests skip when it shows, listed apart as the device not prepared.
- Going back to a page allows parts that change by themselves, such as carousels, if the rest is where it was.

## 0.3.1

Changes that can need action:

- `run` includes the new `media/` scenarios; servoshell fails some of them today, which then need expectations.
- New dependency `av` (PyAV), to read the sound of screen recordings.

Other changes:

- Video scenarios: playback, seeking, sizes, fullscreen, memory and sound, also from screen recordings on HarmonyOS.
- The fixture server answers byte-range requests.

## 0.3.0

- The report compares old, new and reference renderings side by side, with a verdict per page from the reference.
- Whether a change moved toward the reference allows for content a few pixels apart (`toward_reference` in `diff.json`).
- Changes that are only anti-aliasing are marked `minor` and left out of the verdicts.
- The report flags captures that weren't compared and regions that stopped matching the reference.
- `run --standalone-report` and `report --standalone` write `report-standalone.html`, one file with the images inlined.

## 0.2.0

Changes that can need action:

- A missing `--expectations` file is an error; before, the run expected every test to pass.
- Statuses: a WebDriver command that gets no answer is TIMEOUT, not FAIL; servoshell exiting at start-up is CRASH,
  not FAIL; failing to start it is FAIL, not CRASH. Expectations may need updating.
- New dependencies `opencv-python-headless` and `numpy`.

Other changes:

- Page scenario comparisons pass or fail at once and describe their differences in the background, 2.5 times as fast;
  `diff.json` is complete when the run ends, with `description_error` where describing failed or was stopped.
- Ink readings count content wider than strokes, such as a thick stroke, as ink.
- WebDriver connections to servoshell and chromedriver ignore `http_proxy`.
