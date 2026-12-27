# backend/utils/error_handlers.py
from flask import jsonify

def setup_error_handlers(app):
    """Setup comprehensive error handlers"""
    
    @app.errorhandler(400)
    def bad_request(error):
        return jsonify({
            'error': 'Bad Request',
            'message': 'The request could not be understood by the server',
            'status_code': 400
        }), 400
    
    @app.errorhandler(401)
    def unauthorized(error):
        return jsonify({
            'error': 'Unauthorized',
            'message': 'Authentication required',
            'status_code': 401
        }), 401
    
    @app.errorhandler(403)
    def forbidden(error):
        return jsonify({
            'error': 'Forbidden',
            'message': 'Insufficient permissions',
            'status_code': 403
        }), 403
    
    @app.errorhandler(404)
    def not_found(error):
        return jsonify({
            'error': 'Not Found',
            'message': 'The requested resource was not found',
            'status_code': 404
        }), 404
    
    @app.errorhandler(405)
    def method_not_allowed(error):
        return jsonify({
            'error': 'Method Not Allowed',
            'message': 'The method is not allowed for this endpoint',
            'status_code': 405
        }), 405
    
    @app.errorhandler(429)
    def rate_limit_exceeded(error):
        return jsonify({
            'error': 'Rate Limit Exceeded',
            'message': 'Too many requests. Please try again later.',
            'status_code': 429
        }), 429
    
    @app.errorhandler(500)
    def internal_error(error):
        return _internal_error_response(app, getattr(error, 'original_exception', None) or error)

    # Domain errors raised by the services map to their own status codes, so an
    # endpoint that forgets to catch one still answers with a clear message.
    from services.posting_service import PostingError
    from services.dimensions import DimensionError
    from services.two_factor_service import TwoFactorError
    from utils.query_params import InputError
    from marshmallow import ValidationError
    from sqlalchemy.exc import IntegrityError
    from werkzeug.exceptions import HTTPException

    @app.errorhandler(PostingError)
    def posting_error(error):
        _rollback()
        return jsonify({'message': error.message}), error.status

    @app.errorhandler(DimensionError)
    @app.errorhandler(TwoFactorError)
    @app.errorhandler(InputError)
    def domain_value_error(error):
        _rollback()
        return jsonify({'message': str(error)}), 400

    @app.errorhandler(ValidationError)
    def schema_error(error):
        return jsonify({'message': 'Validation failed', 'errors': error.messages}), 400

    @app.errorhandler(IntegrityError)
    def integrity_error(error):
        _rollback()
        app.logger.warning('Integrity error: %s', error.orig.__class__.__name__ if error.orig else error)
        return jsonify({'message': 'The change conflicts with existing data (duplicate or referenced record)'}), 409

    # Every JSON body the API accepts is an object: refuse anything else
    # (a list, a number, a string) before a view calls data.get(...) on it.
    # Invalid JSON is left to the view's own get_json() (400).
    @app.before_request
    def json_body_must_be_an_object():
        from flask import request
        if request.method in ('POST', 'PUT', 'PATCH') and request.is_json:
            data = request.get_json(silent=True)
            if data is not None and not isinstance(data, dict):
                return jsonify({'message': 'The request body must be a JSON object'}), 400
        return None

    @app.errorhandler(Exception)
    def handle_exception(e):
        if isinstance(e, HTTPException):
            return e  # keeps its status code (and the handlers above)
        return _internal_error_response(app, e)


def _rollback():
    from models import db
    try:
        db.session.rollback()
    except Exception:  # pragma: no cover - the session may already be unusable
        pass


def _internal_error_response(app, error):
    """Log the full traceback; tell the client only the request id to quote."""
    from flask import g
    _rollback()
    request_id = g.get('request_id')
    app.logger.error('Unhandled exception (request %s): %s', request_id, error.__class__.__name__,
                     exc_info=error if isinstance(error, BaseException) else None)
    body = {'error': 'Internal Server Error', 'message': 'An unexpected error occurred',
            'status_code': 500, 'request_id': request_id}
    if app.debug and isinstance(error, BaseException):
        body['detail'] = str(error)
    return jsonify(body), 500


def internal_error_reference(error):
    """For endpoints that catch exceptions themselves: log it and return the
    request id to put in the response instead of the raw error text (which can
    contain SQL, file paths or data)."""
    from flask import current_app, g
    current_app.logger.error('Request %s failed: %s', g.get('request_id'), error.__class__.__name__,
                             exc_info=error)
    return g.get('request_id')
