"""Apps that show their pages in the system web view: the bundled definitions in apps/ and those --webview-apps names.
Each tab of an app is a test_tab, each visit a test_visit, and each tab but the home tab a test_return, which comes
back to the home tab from it; see flows.py."""

from pathlib import Path

import pytest

from . import flows

pytestmark = [pytest.mark.platform("ohos"), pytest.mark.explicit]

BUNDLED = Path(__file__).parent / "apps"


def pytest_generate_tests(metafunc):
    if "case" not in metafunc.fixturenames:
        return
    apps = flows.load([BUNDLED, *metafunc.config.getoption("webview_apps")])
    test = metafunc.function.__name__
    cases = [pytest.param((app, item), id=f"{app.name}-{item.name}") for app in apps for item in _items(app, test)]
    items = {"test_visit": "visits", "test_return": "tabs besides the home tab"}.get(test, "tabs")
    none = pytest.param(None, id="none", marks=pytest.mark.skip(reason=f"no app defines {items}; see --webview-apps"))
    metafunc.parametrize("case", cases or [none])


def _items(app, test):
    if test == "test_visit":
        return app.visits
    if test == "test_return":
        home = flows.home_tab(app)
        return [tab for tab in app.tabs if tab is not home] if home else []
    return app.tabs


@pytest.fixture
def app(case, device, artifacts, request):
    spec = case[0]
    url = request.getfixturevalue("pages").url(spec.start_page) if spec.start_page else None
    yield from flows.launch(spec, device, artifacts, url)


def test_tab(app, case):
    flows.check_tab(app, case[1])


def test_visit(app, case):
    flows.check_visit(app, case[1])


def test_return(app, case):
    flows.check_return(app, flows.home_tab(case[0]), case[1])
