# backend/utils/query_params.py
"""Parsing of request values. Malformed input is the caller's mistake: it
must answer 400 with a clear message, never 500.

InputError is a ValueError, so code that already catches ValueError keeps
working; anything that does not catch it gets a 400 from the error handler
(utils/error_handlers.py).
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


class InputError(ValueError):
    """A request value is malformed; the message is safe to show (400)."""


def parse_bool(value):
    """Query-string boolean: 'true', '1', 'yes', 'on' (any case) are True,
    anything else is False. Comparing a Boolean column with the raw string
    instead gives wrong results (or errors) depending on the database."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def parse_date(value, field='date'):
    """'YYYY-MM-DD' -> date. Raises InputError for anything else."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip(), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise InputError(f'Invalid {field}: use the format YYYY-MM-DD')


def parse_decimal(value, field='amount'):
    """Number (or numeric string) -> Decimal. Raises InputError for anything else."""
    if isinstance(value, bool):
        raise InputError(f'Invalid {field}: a number is required')
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise InputError(f'Invalid {field}: a number is required')
    if not result.is_finite():
        raise InputError(f'Invalid {field}: a number is required')
    return result
