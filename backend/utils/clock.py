# backend/utils/clock.py
"""Current UTC time as a naive datetime (Phase 9).

The database columns hold naive UTC datetimes. datetime.utcnow() and
datetime.utcfromtimestamp() return exactly that but are deprecated since
Python 3.12; these helpers return the same values without the warning.
"""
from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utc_from_timestamp(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(tzinfo=None)
