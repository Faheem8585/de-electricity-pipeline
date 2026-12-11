"""The extraction window, defined in German local calendar days.

The window is defined in local days, not UTC days, on purpose. A window of
UTC days would start at 01:00 or 02:00 German time, so the first and last
local day would be partial and the 24-hour rule could not be tested.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from de_power.config import LOCAL_TZ

_UTC = dt.UTC


@dataclass(frozen=True)
class Window:
    start_local_date: dt.date  # first local day, inclusive
    end_local_date: dt.date  # last local day, inclusive

    def __post_init__(self) -> None:
        if self.end_local_date < self.start_local_date:
            raise ValueError("end date is before start date")

    @property
    def start_utc(self) -> dt.datetime:
        """UTC instant of local midnight at the start of the first day."""
        return _local_midnight_utc(self.start_local_date)

    @property
    def end_utc_exclusive(self) -> dt.datetime:
        """UTC instant of local midnight after the last day (exclusive bound)."""
        return _local_midnight_utc(self.end_local_date + dt.timedelta(days=1))

    @property
    def start_ms(self) -> int:
        return int(self.start_utc.timestamp() * 1000)

    @property
    def end_ms_exclusive(self) -> int:
        return int(self.end_utc_exclusive.timestamp() * 1000)


def _local_midnight_utc(day: dt.date) -> dt.datetime:
    local = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ZoneInfo(LOCAL_TZ))
    return local.astimezone(_UTC)
