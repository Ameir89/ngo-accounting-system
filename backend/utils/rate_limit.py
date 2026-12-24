# backend/utils/rate_limit.py
"""Shared Flask-Limiter instance.

Storage comes from RATELIMIT_STORAGE_URI (see config.py). Use Redis in any
deployment with more than one worker process: with the in-memory store each
Gunicorn worker keeps its own counters.

The client IP comes from request.remote_addr. Behind a reverse proxy, set
TRUSTED_PROXY_COUNT so ProxyFix rewrites remote_addr from X-Forwarded-For;
the header is never trusted directly (it can be spoofed by any client).
"""
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, default_limits=[])
