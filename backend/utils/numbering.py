# backend/utils/numbering.py
"""Document numbering (journal entries, grants, projects, suppliers, POs, payments).

Numbers are derived from the highest existing number with the same prefix,
not from count(): count()+1 re-issues a number after a deletion and then
fails on the unique constraint.

Two concurrent requests can still compute the same number. The unique
constraint on the number column catches that; callers wrap the insert with
`save_with_unique_number`, which retries with the next number.
"""
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import db


def next_number(column, prefix, width):
    """Next `prefix` + zero-padded sequence for `column` (a model column)."""
    rows = db.session.query(column).filter(column.like(f'{prefix}%')).all()
    highest = 0
    for (value,) in rows:
        suffix = value[len(prefix):]
        if suffix.isdigit():  # ignore numbers that use a longer prefix
            highest = max(highest, int(suffix))
    return f"{prefix}{highest + 1:0{width}d}"


def save_with_unique_number(build, column, prefix, width, attempts=5):
    """Create a record numbered `prefix`+sequence, retrying on number collisions.

    build(number) must add the new object(s) to the session (and may flush)
    and return the main object. The session is committed here. On a collision
    the transaction is rolled back and build() is called again with a fresh
    number, so build() must be safe to re-run.
    """
    last_error = None
    for _ in range(attempts):
        number = next_number(column, prefix, width)
        try:
            obj = build(number)
            db.session.commit()
            return obj
        except IntegrityError as error:
            db.session.rollback()
            last_error = error
            # Retry only if the collision is on the number itself
            if db.session.query(func.count()).filter(column == number).scalar() == 0:
                raise
    raise last_error
