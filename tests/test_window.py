import datetime as dt

import pytest

from de_power.window import Window

UTC = dt.UTC


def test_winter_window_starts_at_23h_utc_previous_day():
    w = Window(dt.date(2026, 1, 1), dt.date(2026, 1, 1))
    assert w.start_utc == dt.datetime(2025, 12, 31, 23, tzinfo=UTC)
    assert w.end_utc_exclusive == dt.datetime(2026, 1, 1, 23, tzinfo=UTC)


def test_summer_window_starts_at_22h_utc():
    w = Window(dt.date(2026, 7, 1), dt.date(2026, 7, 1))
    assert w.start_utc == dt.datetime(2026, 6, 30, 22, tzinfo=UTC)


@pytest.mark.parametrize(
    ("day", "hours"),
    [(dt.date(2026, 3, 29), 23), (dt.date(2026, 10, 25), 25), (dt.date(2026, 6, 1), 24)],
)
def test_local_day_lengths(day, hours):
    w = Window(day, day)
    assert (w.end_utc_exclusive - w.start_utc) == dt.timedelta(hours=hours)


def test_ms_bounds_match_datetimes():
    w = Window(dt.date(2026, 1, 1), dt.date(2026, 12, 10))
    assert w.start_ms == int(w.start_utc.timestamp() * 1000)
    # 344 local days with one 23-hour and one 25-hour day = 8,256 hours
    assert (w.end_ms_exclusive - w.start_ms) // 3_600_000 == 8256


def test_reversed_window_raises():
    with pytest.raises(ValueError):
        Window(dt.date(2026, 2, 1), dt.date(2026, 1, 1))
