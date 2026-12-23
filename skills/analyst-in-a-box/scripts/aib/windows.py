"""Calendar helper for a window: the days inside it.

A window is a (first_day, last_day) pair, both ends included. This file only lists days. It does not choose a
window, pick a comparison period or step back in time; the caller gives every window explicitly.
"""

from __future__ import annotations

import datetime as dt

DAY = dt.timedelta(days=1)


def days(w: tuple) -> list[dt.date]:
    return [w[0] + i * DAY for i in range((w[1] - w[0]).days + 1)]
