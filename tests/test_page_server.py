import urllib.error
import urllib.request

import pytest

from servo_embedder_tests.pages import PageServer

BODY = bytes(range(100))


@pytest.fixture
def server(tmp_path):
    (tmp_path / "data.bin").write_bytes(BODY)
    server = PageServer([tmp_path]).start()
    yield server
    server.stop()


def _get(server, range_header=None):
    request = urllib.request.Request(server.url("data.bin"))
    if range_header:
        request.add_header("Range", range_header)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def test_whole_file_without_range(server):
    status, headers, body = _get(server)
    assert (status, headers["Accept-Ranges"], body) == (200, "bytes", BODY)


@pytest.mark.parametrize(
    ("range_header", "start", "end"),
    [("bytes=10-19", 10, 19), ("bytes=90-", 90, 99), ("bytes=-5", 95, 99), ("bytes=95-200", 95, 99)],
)
def test_one_range(server, range_header, start, end):
    status, headers, body = _get(server, range_header)
    assert status == 206
    assert headers["Content-Range"] == f"bytes {start}-{end}/{len(BODY)}"
    assert body == BODY[start : end + 1]


def test_range_past_the_end(server):
    status, headers, body = _get(server, "bytes=100-")
    assert (status, headers["Content-Range"], body) == (416, f"bytes */{len(BODY)}", b"")


def test_unsupported_range_gets_the_whole_file(server):
    status, _, body = _get(server, "bytes=0-1,5-6")
    assert (status, body) == (200, BODY)


def test_range_unit_is_case_insensitive(server):
    status, _, body = _get(server, "BYTES=10-19")
    assert (status, body) == (206, BODY[10:20])


@pytest.mark.parametrize(
    ("range_header", "status", "body"),
    [
        ("bytes=0010-0019", 206, BODY[10:20]),
        ("bytes=10-" + "9" * 5000, 206, BODY[10:]),
        ("bytes=" + "9" * 5000 + "-", 416, b""),
    ],
)
def test_long_positions(server, range_header, status, body):
    assert _get(server, range_header)[::2] == (status, body)
