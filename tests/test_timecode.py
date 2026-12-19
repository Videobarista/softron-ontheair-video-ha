"""Timecode parser tests."""

from __future__ import annotations

import pytest

from custom_components.softron_ontheair_video.timecode import (
    format_hhmmss,
    looks_like_timecode,
    parse_timecode,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (10.05, 10.05),
        (47, 47.0),
        ("10.05", 10.05),
        ("00:00:10", 10.0),
        ("01:02:03", 3723.0),
        ("01:02:03:12", 3723.48),
        ("01:02:03;12", 3723.48),
        ("00:01:02.500", 62.5),
        ("-00:00:05", -5.0),
        ("02:30", 150.0),
        ("00:00:00:00", 0.0),
    ],
)
def test_parse_valid(value: object, expected: float) -> None:
    """Every representation OnTheAir Video uses becomes seconds."""
    result = parse_timecode(value, 25.0)
    assert result is not None
    assert result == pytest.approx(expected)


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", "nonsense", True, False, [], {}, "1:2:3:4:5", "x" * 1000, float("nan")],
)
def test_parse_invalid(value: object) -> None:
    """Garbage never raises and never becomes a number."""
    assert parse_timecode(value) is None


def test_frames_use_the_frame_rate() -> None:
    """Frame counts are converted with the reported frame rate."""
    assert parse_timecode("00:00:01:15", 30.0) == pytest.approx(1.5)
    assert parse_timecode("00:00:01:15", 0) == pytest.approx(1.6)  # falls back to 25


def test_absurd_values_are_rejected() -> None:
    """A clip time of millions of hours is not a clip time."""
    assert parse_timecode(10**12) is None


def test_format() -> None:
    """Seconds are shown as HH:MM:SS."""
    assert format_hhmmss(3723.48) == "01:02:03"
    assert format_hhmmss(-5) == "-00:00:05"
    assert format_hhmmss(None) is None


def test_looks_like_timecode() -> None:
    """Only colon separated strings count as timecode."""
    assert looks_like_timecode("00:00:10:00")
    assert not looks_like_timecode("10.5")
    assert not looks_like_timecode(10)
