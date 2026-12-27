# Enhanced Flask application with comprehensive security
# backend/app.py
from flask import Flask, request, jsonify, g
from flask_cors import CORS
from flask_jwt_extended import JWTManager, jwt_required, get_jwt_identity
from flask_marshmallow import Marshmallow
from flask_talisman import Talisman
from flask_migrate import Migrate
from datetime import datetime, timedelta
import os
from functools import wraps
import json
import logging

MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'migrations')
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix

from utils.cors_config import setup_cors
from utils.rate_limit import limiter
from services.token_service import is_token_revoked
from config import config
from models import db, User, Role
from utils.security import SecurityManager
from utils.request_validator import RequestValidator
from utils.error_handlers import setup_error_handlers
from utils.observability import init_observability

# Import API blueprints
from api.auth import auth_bp
from api.accounts import accounts_bp
from api.journals import journals_bp
from api.reports import reports_bp
from api.grants import grants_bp
from api.suppliers import suppliers_bp
from api.assets import assets_bp
from api.projects import projects_bp
from api.cost_centers import cost_centers_bp
from api.donors import donors_bp
from api.budgets import budgets_bp
from api.currencies import currencies_bp
from api.dashboard import dashboard_bp
from api.data_exchange import data_exchange_bp
from api.users import users_bp
from api.organization import organization_bp
from api.audit import audit_bp
from api.periods import periods_bp
from api.treasury import treasury_bp
from api.attachments import attachments_bp
from api.grant_management import grant_management_bp
from api.project_management import project_management_bp
from api.procurement import procurement_bp
from api.governance import governance_bp

def create_app(config_name=None, config_overrides=None):
    """Application factory pattern with enhanced security.

    config_overrides (dict) is applied after the config class, e.g. by tests
    that point several app instances at one database.
    """
    app = Flask(__name__)

    # Load configuration
    config_name = config_name or os.environ.get('FLASK_ENV', 'development')
    app.config.from_object(config[config_name])
    if config_overrides:
        app.config.update(config_overrides)
    config[config_name].init_app(app)
    
    # Trust X-Forwarded-* only from the configured number of reverse proxies
    proxy_count = app.config.get('TRUSTED_PROXY_COUNT', 0)
    if proxy_count > 0:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_count, x_proto=proxy_count,
                                x_host=proxy_count, x_prefix=proxy_count)

    # Security headers. This is a JSON API: lock the CSP down completely.
    force_https = app.config.get('FORCE_HTTPS', False)
    Talisman(
        app,
        force_https=force_https,
        strict_transport_security=force_https,
        session_cookie_secure=force_https,
        content_security_policy={'default-src': "'none'", 'frame-ancestors': "'none'"},
        frame_options='DENY',
        referrer_policy='no-referrer',
    )

    # Initialize extensions
    db.init_app(app)
    # Schema changes go through Alembic revisions in backend/migrations
    # (python database_setup.py upgrade), not db.create_all().
    Migrate(app, db, directory=MIGRATIONS_DIR, compare_type=True, render_as_batch=True)

    # Setup CORS BEFORE registering blueprints
    setup_cors(app)

    jwt = JWTManager(app)

    # Reject revoked tokens (logout, logout-all, password change, deactivation)
    # Issue time in microseconds (Phase 8): "iat" has one-second resolution, so
    # a token issued in the same second as a revocation (password change,
    # log out everywhere) used to count as revoked. See token_service.
    @jwt.additional_claims_loader
    def _issue_time_claim(identity):
        from services.token_service import issue_time_claim
        return issue_time_claim()

    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        return is_token_revoked(jwt_payload)

    # Rate limiting (per-route limits are declared on the sensitive endpoints)
    limiter.init_app(app)

    # Setup logging, then request IDs, request logs, /metrics and Sentry
    setup_logging(app)
    init_observability(app)

    # JWT error handlers: never log token contents or claims
    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        app.logger.info("JWT expired for sub=%s", jwt_payload.get('sub'))
        return jsonify({'message': 'Token has expired'}), 401

    @jwt.invalid_token_loader
    def invalid_token_callback(error):
        app.logger.warning("Invalid JWT presented: %s", error)
        return jsonify({'message': 'Invalid token'}), 401

    @jwt.unauthorized_loader
    def missing_token_callback(error):
        return jsonify({'message': 'Authorization token required'}), 401

    @jwt.revoked_token_loader
    def revoked_token_callback(jwt_header, jwt_payload):
        app.logger.info("Revoked JWT used for sub=%s", jwt_payload.get('sub'))
        return jsonify({'message': 'Token has been revoked'}), 401

    # # Handle OPTIONS requests for all routes
    # @app.before_request
    # def handle_preflight():
    #     if request.method == "OPTIONS":
    #         response = jsonify()
    #         response.headers.add("Access-Control-Allow-Origin", "*")
    #         response.headers.add('Access-Control-Allow-Headers', "*")
    #         response.headers.add('Access-Control-Allow-Methods', "*")
    #         return response
    
    # # Request preprocessing
    # @app.before_request
    # def before_request():
    #     # Security checks
    #     if not security_manager.is_request_allowed(request):
    #         return jsonify({'message': 'Request blocked by security policy'}), 403
        
    #     # Rate limiting for sensitive endpoints
    #     if request.endpoint and any(sensitive in request.endpoint for sensitive in ['auth', 'admin']):
    #         # Apply stricter rate limiting
    #         pass
        
    #     # Log requests for audit
    #     if request.method in ['POST', 'PUT', 'DELETE']:
    #         app.logger.info(f"API Request: {request.method} {request.path} from {request.remote_addr}")
    
    # Register blueprints with version prefix
    api_prefix = '/api/v1'
    
    app.register_blueprint(auth_bp, url_prefix=api_prefix + '/auth')
    app.register_blueprint(accounts_bp, url_prefix=api_prefix + '/accounts')
    app.register_blueprint(journals_bp, url_prefix=api_prefix + '/journal-entries')
    app.register_blueprint(reports_bp, url_prefix=api_prefix + '/reports')
    app.register_blueprint(grants_bp, url_prefix=api_prefix + '/grants')
    app.register_blueprint(suppliers_bp, url_prefix=api_prefix + '/suppliers')
    app.register_blueprint(assets_bp, url_prefix=api_prefix + '/assets')
    app.register_blueprint(projects_bp, url_prefix=api_prefix + '/projects')
    app.register_blueprint(cost_centers_bp, url_prefix=api_prefix + '/cost-centers')
    app.register_blueprint(donors_bp, url_prefix=api_prefix + '/donors')
    app.register_blueprint(budgets_bp, url_prefix=api_prefix + '/budgets')
    app.register_blueprint(currencies_bp, url_prefix=api_prefix + '/currencies')
    app.register_blueprint(dashboard_bp, url_prefix=api_prefix + '/dashboard')
    app.register_blueprint(data_exchange_bp, url_prefix=api_prefix + '/data-exchange')
    app.register_blueprint(users_bp, url_prefix=api_prefix + '/users')
    app.register_blueprint(organization_bp, url_prefix=api_prefix + '/organization')
    app.register_blueprint(audit_bp, url_prefix=api_prefix + '/audit')
    app.register_blueprint(periods_bp, url_prefix=api_prefix + '/fiscal-years')
    app.register_blueprint(treasury_bp, url_prefix=api_prefix + '/treasury')
    app.register_blueprint(attachments_bp, url_prefix=api_prefix + '/attachments')
    app.register_blueprint(grant_management_bp, url_prefix=api_prefix + '/grants')
    app.register_blueprint(project_management_bp, url_prefix=api_prefix + '/projects')
    app.register_blueprint(procurement_bp, url_prefix=api_prefix + '/procurement')
    app.register_blueprint(governance_bp, url_prefix=api_prefix + '/governance')

    
    # Health check. Anonymous callers (load balancers, the deploy script, the
    # frontend) only learn whether the service and its database answer;
    # version and CPU/memory figures need "Authorization: Bearer <METRICS_TOKEN>"
    # (Phase 7, security guide gap 14). 503 when the database does not answer.
    @app.route('/health')
    @app.route('/api/v1/health')  # the frontend calls it under the API prefix
    def health_check():
        import secrets as _secrets
        now = datetime.utcnow().isoformat()
        try:
            db.session.execute(text('SELECT 1'))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            app.logger.error("Health check failed: %s", e.__class__.__name__)
            return jsonify({'status': 'unhealthy', 'database': 'unavailable', 'timestamp': now}), 503

        health_status = {'status': 'healthy', 'database': 'connected', 'timestamp': now}
        token = app.config.get('METRICS_TOKEN')
        supplied = request.headers.get('Authorization', '')
        if token and _secrets.compare_digest(supplied.encode(), f'Bearer {token}'.encode()):
            import psutil
            cpu_percent = psutil.cpu_percent()
            memory_percent = psutil.virtual_memory().percent
            health_status['version'] = app.config.get('VERSION', '1.0.0')
            health_status['system'] = {'cpu_usage': f"{cpu_percent}%", 'memory_usage': f"{memory_percent}%"}
            alerts = []
            if cpu_percent > 80:
                alerts.append(f"High CPU usage: {cpu_percent}%")
            if memory_percent > 85:
                alerts.append(f"High memory usage: {memory_percent}%")
            if alerts:
                health_status['status'] = 'warning'
                health_status['alerts'] = alerts
        return jsonify(health_status)
    
    # API documentation endpoint
    @app.route('/api/docs')
    def api_docs():
        return jsonify({
            'api_version': 'v1',
            'endpoints': {
                'authentication': f'{api_prefix}/auth',
                'accounts': f'{api_prefix}/accounts',
                'journal_entries': f'{api_prefix}/journal-entries',
                'reports': f'{api_prefix}/reports',
                'grants': f'{api_prefix}/grants',
                'suppliers': f'{api_prefix}/suppliers',
                'assets': f'{api_prefix}/assets',
                'projects': f'{api_prefix}/projects',
                'cost_centers': f'{api_prefix}/cost-centers',
                'donors': f'{api_prefix}/donors',
                'budgets': f'{api_prefix}/budgets',
                'currencies': f'{api_prefix}/currencies',
                'dashboard': f'{api_prefix}/dashboard',
                'data_exchange': f'{api_prefix}/data-exchange',
                'users': f'{api_prefix}/users',
                'organization': f'{api_prefix}/organization',
                'audit': f'{api_prefix}/audit'
            },
            'documentation': 'https://docs.your-ngo-system.org/api'
        })
    
    # Setup error handlers
    setup_error_handlers(app)
    
    return app

def setup_logging(app):
    """Setup comprehensive logging"""
    if not app.debug:
        # Production logging
        import logging
        from logging.handlers import RotatingFileHandler
        
        if not os.path.exists('logs'):
            os.makedirs('logs')
        
        file_handler = RotatingFileHandler('logs/ngo_accounting.log', maxBytes=10240000, backupCount=10)
        file_handler.setFormatter(logging.Formatter(
            '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
        ))
        file_handler.setLevel(logging.INFO)
        app.logger.addHandler(file_handler)
        
        app.logger.setLevel(logging.INFO)
        app.logger.info('NGO Accounting System startup')

# Create app instance
app = create_app()

if __name__ == '__main__':
    # Local development server only; production runs under gunicorn.
    app.run(debug=app.debug, host=os.environ.get('FLASK_RUN_HOST', '127.0.0.1'), port=5000)