# backend/api/users/__init__.py
"""User and role management API (/api/v1/users), split by area (Phase 9).

    blueprint.py   users_bp and the shared request validator
    guards.py      privilege-escalation checks (security guide 4.5)
    accounts.py    user accounts
    passwords.py   change / reset password, unlock
    activity.py    activity log, effective permissions
    roles.py       roles, role 2FA, user 2FA reset
    analytics.py   analytics

Importing the package registers every route; URLs and endpoint names are
those of the former single module (tests/test_api_packages.py).
"""
from .blueprint import users_bp
from . import accounts, activity, analytics, guards, passwords, roles  # noqa: F401  (registers the routes)

__all__ = ['users_bp']
