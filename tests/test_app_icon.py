"""The iPhone icon: every size iOS asks for, square and without transparency
(App Store Connect refuses a 1024 icon that has any)."""

import struct
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SIZES = (20, 29, 40, 58, 60, 76, 80, 87, 120, 152, 167, 180, 1024)
RGB = 2


@pytest.mark.parametrize("size", SIZES)
def test_every_ios_size_is_there_square_and_opaque(size):
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    icon = config["tool"]["briefcase"]["app"]["distrava"]["iOS"]["icon"]
    data = (ROOT / f"{icon}-{size}.png").read_bytes()
    width, height, _depth, colour = struct.unpack(">IIBB", data[16:26])

    assert (width, height) == (size, size)
    assert colour == RGB and b"tRNS" not in data


@pytest.mark.parametrize("size", (640, 1280, 1920))
def test_the_launch_picture_is_ours_not_the_packagers_default(size):
    data = (ROOT / "mobile" / "icons" / f"distrava-{size}.png").read_bytes()
    assert struct.unpack(">II", data[16:24]) == (size, size)


def test_the_mac_window_uses_our_icon():
    # Read as text: importing run.py would open the real database.
    assert 'icon=str(ICON)' in (ROOT / "run.py").read_text()
    data = (ROOT / "mobile" / "icons" / "distrava-mac.png").read_bytes()
    width, height, _depth, colour = struct.unpack(">IIBB", data[16:26])
    # With transparency: macOS shows a Dock icon as it is, without rounding it.
    assert (width, height, colour) == (1024, 1024, 6)
