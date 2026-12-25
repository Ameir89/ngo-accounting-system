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
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=8)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=30)
    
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

config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig
}