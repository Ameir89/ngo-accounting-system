# backend/utils/query_params.py


def parse_bool(value):
    """Query-string boolean: 'true', '1', 'yes', 'on' (any case) are True,
    anything else is False. Comparing a Boolean column with the raw string
    instead gives wrong results (or errors) depending on the database."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')
