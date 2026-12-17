from typing import NoReturn

import pytest

# How the message of a test that `skip_unprepared` skipped starts.
UNPREPARED = "the device isn't prepared: "


class ScenarioError(RuntimeError):
    """The harness or the device failed, as opposed to the app under test."""


class ScenarioTimeout(AssertionError):
    """A wait in a scenario ran out of time. Reported as TIMEOUT."""


class AppCrashed(AssertionError):
    """The app under test exited during the test. Reported as CRASH."""


def skip_unprepared(reason: str) -> NoReturn:
    """Skips a test because the device isn't prepared for it, e.g. the app it tests isn't installed or nobody is logged
    in to it; `reason` says what to do. The summaries list these skips apart from those by design."""
    pytest.skip(UNPREPARED + reason)
