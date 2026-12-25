import os
from flask_cors import CORS

ALLOWED_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"]
ALLOWED_HEADERS = ["Content-Type", "Authorization", "X-Requested-With", "X-CSRF-Token",
                   "X-Request-ID", "Accept", "Origin"]
EXPOSED_HEADERS = ["X-Total-Count", "X-Page-Count", "X-Request-ID"]


def _configured_origins():
    """Comma-separated CORS_ORIGINS (CORS_ALLOWED_ORIGINS accepted for compatibility)."""
    raw = os.getenv("CORS_ORIGINS") or os.getenv("CORS_ALLOWED_ORIGINS", "")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def setup_cors(app):
    """Configure CORS from a single source.

    Browsers authenticate with httpOnly cookies, so credentials are allowed and
    the origins are always an explicit list (never "*": with credentials that
    would let any site call the API as the signed-in user). In debug/testing the
    local frontend origins (Config.CORS_ORIGINS) are allowed as well as any in
    the CORS_ORIGINS environment variable. When the frontend is served from the
    same origin (nginx proxying /api), no CORS origin is needed at all.
    """
    origins = _configured_origins()
    if app.debug or app.testing:
        origins = list(dict.fromkeys(origins + list(app.config.get("CORS_ORIGINS") or [])))
    if not origins:
        app.logger.warning("CORS: no CORS_ORIGINS configured - cross-origin requests will be refused")
    app.logger.info("CORS: allowed origins: %s", origins)

    CORS(
        app,
        resources={r"/api/*": {"origins": origins}, r"/health": {"origins": origins}},
        methods=ALLOWED_METHODS,
        allow_headers=ALLOWED_HEADERS,
        expose_headers=EXPOSED_HEADERS,
        supports_credentials=True,
    )
