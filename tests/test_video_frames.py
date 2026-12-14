import pytest
from PIL import Image, ImageDraw

from servo_embedder_tests import video_frames as vf


def _frame(index, scale=1.0, offset=(0, 0), canvas=(800, 600), grey=None, size=(640, 360)):
    """A screenshot-like image with the code of `index` drawn into a box at `offset`, `scale` times `size`."""
    image = Image.new("RGB", canvas, (40, 40, 40))
    draw = ImageDraw.Draw(image)
    cell_width, cell_height = size[0] * scale / vf.COLUMNS, size[1] * scale * vf.CELL_HEIGHT
    for bit, value in enumerate(vf.cells(index)):
        x = offset[0] + bit % vf.COLUMNS * cell_width
        y = offset[1] + bit // vf.COLUMNS * cell_height
        colour = grey if grey is not None else (255 if value else 0)
        draw.rectangle((x, y, x + cell_width - 1, y + cell_height - 1), fill=(colour, colour, colour))
    box = (offset[0], offset[1], offset[0] + size[0] * scale, offset[1] + size[1] * scale)
    return image, box


@pytest.mark.parametrize("index", [0, 1, 90, 135, vf.FRAMES - 1, 4095])
def test_reads_its_index(index):
    image, box = _frame(index)
    assert vf.read(image, box) == index


def test_reads_a_scaled_and_shifted_frame_from_a_box_off_by_a_little():
    image, (left, top, right, bottom) = _frame(201, scale=1.15, offset=(31, 57))
    nudge = 640 / vf.COLUMNS * 1.15 * 0.2
    assert vf.read(image, (left + nudge, top - nudge, right + nudge, bottom - nudge)) == 201


@pytest.mark.parametrize("index", [0, 77, 299])
def test_every_single_wrong_cell_is_detected(index):
    bits = vf.cells(index)
    for position in range(len(bits)):
        flipped = list(bits)
        flipped[position] ^= 1
        assert vf.index_of(flipped) is None, f"cell {position} of frame {index}"


def test_black_white_and_grey_are_no_frame():
    for grey in (0, 255, 128):
        image, box = _frame(5, grey=grey)
        assert vf.read(image, box) is None


@pytest.mark.parametrize("size", [(360, 640), (350, 198), (1920, 1080)])
def test_reads_other_sizes(size):
    image, box = _frame(99, scale=0.5, canvas=(1000, 600), size=size)
    assert vf.read(image, box) == 99


def test_frame_at():
    assert [vf.frame_at(t) for t in (0, 1 / 30, 3.0, 4.5, 9.99, 10.0, 12)] == [0, 1, 90, 135, 299, 299, 299]


def test_playback_metrics_of_a_recording():
    paused_before = [(0.0, 3), (40.0, None), (300.0, 3)]
    playing = [(400.0 + 33.3 * n, 4 + n) for n in range(30) if n != 10]
    stalled = [(playing[-1][0] + 120.0, 34), (playing[-1][0] + 153.3, 35)]
    held_after = [(playing[-1][0] + 500.0, 35), (playing[-1][0] + 700.0, None)]
    metrics = vf.playback_metrics(paused_before + playing + stalled + held_after)
    assert metrics["first"] == 3 and metrics["last"] == 35
    assert (metrics["expected"], metrics["shown"], metrics["dropped"]) == (33, 32, 1)
    assert metrics["longest_hold_ms"] == 120.0
    assert metrics["backwards"] == 0 and metrics["unreadable"] == 0


def test_playback_metrics_without_playback():
    assert vf.playback_metrics([(0.0, 7), (50.0, 7), (90.0, None)])["expected"] == 0


def test_a_box_partly_outside_the_image_is_no_frame():
    image, (left, top, right, bottom) = _frame(42, offset=(0, 0), canvas=(640, 360))
    # Above the image: negative rows would wrap to its bottom.
    assert vf.read(image, (left, top - 360, right, bottom - 360)) is None
    assert vf.read(image, (left + 100, top, right + 100, bottom)) is None


def test_reads_like_the_page_at_the_threshold():
    """The page's decoder averages 0.299 R + 0.587 G + 0.114 B; (177, 176, 177) is just above `LIGHT`."""
    image, box = _frame(201)
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            if pixels[x, y] == (255, 255, 255):
                pixels[x, y] = (177, 176, 177)
    assert vf.read(image, box) == 201


def test_playback_metrics_show_a_freeze_at_the_end():
    frames = [(33.3 * n, n) for n in range(71)] + [(33.3 * 70 + 500.0 * k, 70) for k in range(1, 9)]
    metrics = vf.playback_metrics(frames)
    assert metrics["last"] == 70 and metrics["dropped"] == 0


def test_playback_metrics_count_a_jump_back_at_the_end():
    frames = [(33.3 * n, n) for n in range(40)] + [(33.3 * 40, 10)]
    assert vf.playback_metrics(frames)["backwards"] == 1


def test_playback_metrics_rate_of_timestamps_that_do_not_advance():
    assert vf.playback_metrics([(0.0, n) for n in range(40)])["rate"] == 0
    assert vf.playback_metrics([(33.3 * n, n) for n in range(40)])["rate"] == pytest.approx(30, abs=0.1)
