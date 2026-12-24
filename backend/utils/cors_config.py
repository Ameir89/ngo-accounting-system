# import os
# from flask_cors import CORS

# def setup_cors(app):
#     """Setup CORS configuration"""

#     flask_env = os.getenv("FLASK_ENV", "production")
#     print(f"✅ FLASK_ENV: {flask_env}")

#     if flask_env == "development":
#         # Development CORS - more permissive
#         origins = [
#             "http://localhost:3000",
#             "http://127.0.0.1:3000",
#             "http://localhost:3001",
#             "http://127.0.0.1:3001"
#         ]
#         CORS(
#             app,
#             origins=origins,             # must be specific, not '*'
#             supports_credentials=True,   # ✅ important
#             methods=["GET","POST","PUT","DELETE","OPTIONS","PATCH"],
#             allow_headers=["Content-Type","Authorization","X-Requested-With","X-CSRF-Token","Accept","Origin"],
#             expose_headers=["X-Total-Count","X-Page-Count"],
#         )
#     else:
#         # Production CORS - restrictive
#         allowed_origins = app.config.get("CORS_ORIGINS", [])
#         if isinstance(allowed_origins, str):
#             # allow comma-separated env var like: "https://app.com,https://admin.app.com"
#             allowed_origins = [o.strip() for o in allowed_origins.split(",") if o.strip()]

#         CORS(
#             app,
#             origins=allowed_origins,
#             methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
#             allow_headers=["Content-Type", "Authorization"],
#             # supports_credentials=True,
#             # max_age=3600
#         )
import os
from flask_cors import CORS

ALLOWED_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"]
ALLOWED_HEADERS = ["Content-Type", "Authorization", "X-Requested-With", "X-CSRF-Token", "Accept", "Origin"]
EXPOSED_HEADERS = ["X-Total-Count", "X-Page-Count"]


def _configured_origins():
    """Comma-separated CORS_ORIGINS (CORS_ALLOWED_ORIGINS accepted for compatibility)."""
    raw = os.getenv("CORS_ORIGINS") or os.getenv("CORS_ALLOWED_ORIGINS", "")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def setup_cors(app):
    """Configure CORS from a single source.

    Any origin is allowed only when the app runs in debug or testing mode.
    Otherwise only the origins listed in CORS_ORIGINS are allowed. When the
    frontend is served from the same origin (nginx proxying /api), no CORS
    origin is needed at all.

    Credentials (cookies) are not enabled: the API uses Bearer tokens.
    """
    if app.debug or app.testing:
        app.logger.info("CORS: debug/testing mode - allowing all origins")
        origins = "*"
    else:
        origins = _configured_origins()
        if not origins:
            app.logger.warning("CORS: no CORS_ORIGINS configured - cross-origin requests will be refused")
        app.logger.info("CORS: allowed origins: %s", origins)

    CORS(
        app,
        resources={r"/api/*": {"origins": origins}, r"/health": {"origins": origins}},
        methods=ALLOWED_METHODS,
        allow_headers=ALLOWED_HEADERS,
        expose_headers=EXPOSED_HEADERS,
        supports_credentials=False,
    )
