# backend/config.py
from dotenv import load_dotenv
import os
import secrets
import warnings
from datetime import timedelta

# Load .env file
load_dotenv()
class Config:
    """Base configuration"""
    SECRET_KEY = os.environ.get('SECRET_KEY') 
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # JWT Configuration
    JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY')
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=int(os.environ.get('JWT_ACCESS_MINUTES', '30')))
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=int(os.environ.get('JWT_REFRESH_DAYS', '7')))

    # Browser sessions use httpOnly cookies, so JavaScript (and any XSS) never
    # sees a token. Requests authenticated by cookie must echo the readable
    # csrf_access_token / csrf_refresh_token cookie in the X-CSRF-TOKEN header
    # (double-submit). A Bearer header is still accepted for API clients and is
    # checked first: the browser never adds it on its own, so it needs no CSRF
    # check, and an explicit header is never overridden by a stale cookie.
    JWT_TOKEN_LOCATION = ['headers', 'cookies']
    JWT_COOKIE_SECURE = os.environ.get('JWT_COOKIE_SECURE', 'true').lower() == 'true'
    JWT_COOKIE_SAMESITE = os.environ.get('JWT_COOKIE_SAMESITE', 'Lax')
    JWT_COOKIE_CSRF_PROTECT = True
    JWT_CSRF_IN_COOKIES = True
    JWT_CSRF_CHECK_FORM = False
    JWT_SESSION_COOKIE = False  # cookies last as long as their token
    JWT_ACCESS_COOKIE_PATH = '/api/'
    JWT_REFRESH_COOKIE_PATH = '/api/v1/auth/'
    JWT_ACCESS_CSRF_COOKIE_PATH = '/'
    JWT_REFRESH_CSRF_COOKIE_PATH = '/'
    # Also return tokens in the JSON body (scripts, integrations). Off by
    # default: a token the page can read is a token an XSS can steal.
    AUTH_TOKENS_IN_BODY = os.environ.get('AUTH_TOKENS_IN_BODY', 'false').lower() == 'true'

    # Two-factor authentication. TOTP secrets are encrypted at rest with
    # TWO_FACTOR_ENCRYPTION_KEY (a Fernet key), or a key derived from
    # SECRET_KEY when it is not set: rotating SECRET_KEY then requires users
    # to set up 2FA again, so set a dedicated key in production.
    TWO_FACTOR_ENCRYPTION_KEY = os.environ.get('TWO_FACTOR_ENCRYPTION_KEY')
    # Old keys (comma-separated) still accepted for decryption while
    # "database_setup.py rotate-2fa-key" re-encrypts the secrets.
    TWO_FACTOR_PREVIOUS_KEYS = os.environ.get('TWO_FACTOR_PREVIOUS_KEYS', '')
    TWO_FACTOR_ISSUER = os.environ.get('TWO_FACTOR_ISSUER', 'NGO Accounting')
    MFA_TOKEN_MAX_AGE = 300  # seconds between the password step and the code step

    # Monitoring
    SENTRY_DSN = os.environ.get('SENTRY_DSN')
    SENTRY_ENVIRONMENT = os.environ.get('SENTRY_ENVIRONMENT')
    SENTRY_TRACES_SAMPLE_RATE = float(os.environ.get('SENTRY_TRACES_SAMPLE_RATE', '0'))
    # /metrics (Prometheus) needs "Authorization: Bearer <METRICS_TOKEN>";
    # without a token configured the endpoint is disabled.
    METRICS_TOKEN = os.environ.get('METRICS_TOKEN')
    LOG_FORMAT = os.environ.get('LOG_FORMAT', 'text')  # 'json' for log shippers

    # Background jobs (Celery). Without a broker, tasks run inline.
    CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL') or os.environ.get('REDIS_URL')
    CELERY_RESULT_BACKEND = os.environ.get('CELERY_RESULT_BACKEND')
    CELERY_TASK_ALWAYS_EAGER = os.environ.get('CELERY_TASK_ALWAYS_EAGER', 'false').lower() == 'true'
    # Scheduled jobs act as this user (default: the first active administrator)
    SYSTEM_TASK_USERNAME = os.environ.get('SYSTEM_TASK_USERNAME')
    # Public address of the web app: the base of links in password reset e-mails
    FRONTEND_URL = (os.environ.get('FRONTEND_URL') or 'http://localhost:3000').rstrip('/')
    ORG_EMAIL = os.environ.get('ORG_EMAIL')  # where grant expiry and backup alerts are sent

    # Dashboard overview shared by all users for this many seconds (0 = off);
    # see utils/ttl_cache.py
    DASHBOARD_CACHE_SECONDS = int(os.environ.get('DASHBOARD_CACHE_SECONDS', '60'))

    # Backup and restore (Phase 6). The newest backup may be at most
    # BACKUP_MAX_AGE_HOURS old (the RPO limit) before the daily check alerts.
    BACKUP_MAX_AGE_HOURS = int(os.environ.get('BACKUP_MAX_AGE_HOURS', '26'))
    # A database used for nothing else: the weekly drill empties it and restores into it
    RESTORE_DRILL_DATABASE_URL = os.environ.get('RESTORE_DRILL_DATABASE_URL')
    
    # CORS Configuration
    CORS_ORIGINS = [
        'http://localhost:3000',
        'http://127.0.0.1:3000',
        'http://localhost:3001',
        'http://127.0.0.1:3001'
    ]
    
    # Mail Configuration
    MAIL_SERVER = os.environ.get('MAIL_SERVER')
    MAIL_PORT = int(os.environ.get('MAIL_PORT') or 587)
    MAIL_USERNAME = os.environ.get('MAIL_USERNAME')
    MAIL_PASSWORD = os.environ.get('MAIL_PASSWORD')
    MAIL_USE_TLS = True
    MAIL_USE_SSL = False

    # Attachments (G26): stored under UPLOAD_FOLDER/attachments. Keep this
    # folder on a persistent volume and include it in backups.
    UPLOAD_FOLDER = os.environ.get('UPLOAD_FOLDER') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
    MAX_ATTACHMENT_BYTES = int(os.environ.get('MAX_ATTACHMENT_BYTES') or 10 * 1024 * 1024)
    MAX_CONTENT_LENGTH = MAX_ATTACHMENT_BYTES + 1024 * 1024

    # Rate limiting (Flask-Limiter). Use Redis when running several workers.
    RATELIMIT_STORAGE_URI = (
        os.environ.get('RATELIMIT_STORAGE_URI') or os.environ.get('REDIS_URL') or 'memory://'
    )
    RATELIMIT_IN_MEMORY_FALLBACK_ENABLED = True  # keep limiting if Redis is unreachable
    RATELIMIT_HEADERS_ENABLED = True
    LOGIN_RATE_LIMIT = os.environ.get('LOGIN_RATE_LIMIT', '10 per minute;50 per hour')
    # Lockout (services/session_service.py): an account is locked for 15 minutes
    # after this many failures, from any IP; an IP for 30 minutes after its own limit.
    LOGIN_MAX_FAILURES_PER_ACCOUNT = int(os.environ.get('LOGIN_MAX_FAILURES_PER_ACCOUNT', '5'))
    LOGIN_MAX_FAILURES_PER_IP = int(os.environ.get('LOGIN_MAX_FAILURES_PER_IP', '20'))

    # Security headers / HTTPS. FORCE_HTTPS redirects HTTP to HTTPS and enables HSTS:
    # turn it on only once the site is served over TLS.
    # Deliberately NOT derived from the legacy SSL_REDIRECT variable, so enabling
    # this is an explicit decision once TLS is actually in place.
    FORCE_HTTPS = os.environ.get('FORCE_HTTPS', 'false').lower() == 'true'
    # Number of reverse proxies in front of the app (e.g. 1 for nginx). 0 = trust no
    # X-Forwarded-* header. Required for correct client IPs in rate limiting / lockout.
    TRUSTED_PROXY_COUNT = int(os.environ.get('TRUSTED_PROXY_COUNT', '0'))

    REQUIRED_SECRETS = ('SECRET_KEY', 'JWT_SECRET_KEY')

    @staticmethod
    def init_app(app):
        pass


def _is_weak_secret(value):
    """True for missing, short, or obvious placeholder secrets."""
    if not value or len(value) < 32:
        return True
    lowered = value.lower()
    return any(marker in lowered for marker in ('your-', 'change', 'example', 'secret-key', 'placeholder'))

class DevelopmentConfig(Config):
    """Development configuration"""
    DEBUG = True
    # The dev server runs over plain HTTP
    JWT_COOKIE_SECURE = os.environ.get('JWT_COOKIE_SECURE', 'false').lower() == 'true'

    @classmethod
    def init_app(cls, app):
        Config.init_app(app)
        # Development convenience only: generate throwaway keys when none are set.
        # Tokens become invalid on every restart; set real keys in .env to avoid that.
        for name in cls.REQUIRED_SECRETS:
            if not app.config.get(name):
                app.config[name] = secrets.token_urlsafe(48)
                warnings.warn(f"{name} is not set; using a temporary random key (development only).")

class ProductionConfig(Config):
    """Production configuration"""
    DEBUG = False
    
    @classmethod
    def init_app(cls, app):
        Config.init_app(app)

        # Refuse to start with missing or placeholder secrets
        weak = [name for name in cls.REQUIRED_SECRETS if _is_weak_secret(app.config.get(name))]
        if weak:
            raise RuntimeError(
                "Refusing to start in production: missing or weak secrets: "
                + ", ".join(weak)
                + ". Generate them with: python -c \"import secrets; print(secrets.token_urlsafe(64))\""
            )

        # A malformed 2FA key would break every 2FA login: refuse to start instead
        key = app.config.get('TWO_FACTOR_ENCRYPTION_KEY')
        if key:
            try:
                from cryptography.fernet import Fernet
                Fernet(key.encode() if isinstance(key, str) else key)
            except (ValueError, TypeError):
                raise RuntimeError(
                    "Refusing to start in production: TWO_FACTOR_ENCRYPTION_KEY is not a valid Fernet key. "
                    "Generate one with: python -c \"from cryptography.fernet import Fernet; "
                    "print(Fernet.generate_key().decode())\"")

        # A malformed backup key would only surface at 01:30 when the backup fails
        try:
            from services.backup_crypto import BackupCryptoError, all_keys
            all_keys()
        except BackupCryptoError as error:
            raise RuntimeError(f"Refusing to start in production: {error}")

        # Log to syslog in production
        import logging
        from logging.handlers import SysLogHandler
        syslog_handler = SysLogHandler()
        syslog_handler.setLevel(logging.WARNING)
        app.logger.addHandler(syslog_handler)

class TestingConfig(Config):
    """Testing configuration"""
    TESTING = True
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    WTF_CSRF_ENABLED = False
    SECRET_KEY = 'testing-secret-key-not-for-production-use-0123456789'
    JWT_SECRET_KEY = 'testing-jwt-secret-key-not-for-production-use-0123456789'
    RATELIMIT_STORAGE_URI = 'memory://'
    JWT_COOKIE_SECURE = False
    # Existing API tests authenticate with Bearer tokens from the login body
    AUTH_TOKENS_IN_BODY = True
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_BROKER_URL = None
    DASHBOARD_CACHE_SECONDS = 0  # tests check fresh figures
    METRICS_TOKEN = 'testing-metrics-token'

config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig
}