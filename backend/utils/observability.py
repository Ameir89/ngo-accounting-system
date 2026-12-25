# backend/utils/observability.py
"""Request IDs, structured request logs, Prometheus metrics and Sentry.

- Every request gets an ID: the caller's X-Request-ID when it looks safe,
  otherwise a new one. It is returned in the X-Request-ID response header,
  added to every log line, and attached to Sentry events, so one failing
  request can be followed across nginx, the API logs and Sentry.
- One log line per API request (method, route, status, duration, user id),
  as JSON when LOG_FORMAT=json. Bodies, headers, tokens and query strings are
  never logged.
- /metrics serves Prometheus metrics (request count and latency by route
  template, not by raw URL, so ids do not explode the label set). It needs
  "Authorization: Bearer <METRICS_TOKEN>" and is off when no token is set.
  Under gunicorn with several workers set PROMETHEUS_MULTIPROC_DIR (see
  gunicorn.conf.py) so the numbers cover every worker.
- Sentry starts only when SENTRY_DSN is set. send_default_pii is off and
  before_send strips cookies, auth headers, request bodies and anything that
  looks like a secret.
"""
import json
import logging
import os
import re
import secrets
import time
import uuid

from flask import Response, g, jsonify, request

REQUEST_ID_HEADER = 'X-Request-ID'
_SAFE_REQUEST_ID = re.compile(r'^[A-Za-z0-9._-]{8,64}$')
_SENSITIVE_KEYS = re.compile(r'(pass(word)?|secret|token|authorization|cookie|csrf|api[-_]?key|code)', re.I)

try:  # pragma: no cover - import guard
    import prometheus_client
    from prometheus_client import CollectorRegistry, Counter, Histogram, Gauge
    from prometheus_client import multiprocess as prometheus_multiprocess
except ImportError:  # pragma: no cover
    prometheus_client = None

_metrics = {}


def _get_metrics():
    if prometheus_client is None:
        return None
    if not _metrics:
        _metrics['requests'] = Counter(
            'ngo_http_requests_total', 'HTTP requests', ['method', 'route', 'status'])
        _metrics['latency'] = Histogram(
            'ngo_http_request_duration_seconds', 'HTTP request duration', ['method', 'route'],
            buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
        _metrics['exceptions'] = Counter(
            'ngo_http_exceptions_total', 'Unhandled exceptions', ['route'])
        _metrics['in_progress'] = Gauge(
            'ngo_http_requests_in_progress', 'Requests being served', multiprocess_mode='livesum')
        _metrics['tasks'] = Counter(
            'ngo_background_tasks_total', 'Background task runs', ['task', 'outcome'])
    return _metrics


def record_task(task_name, outcome):
    """Count a background task run (used by tasks.py)."""
    metrics = _get_metrics()
    if metrics:
        metrics['tasks'].labels(task=task_name, outcome=outcome).inc()


class RequestIdFilter(logging.Filter):
    """Adds request_id to every log record (``-`` outside a request)."""

    def filter(self, record):
        try:
            record.request_id = g.get('request_id', '-')
        except RuntimeError:  # no app context
            record.request_id = '-'
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            'ts': self.formatTime(record, '%Y-%m-%dT%H:%M:%S'),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
            'request_id': getattr(record, 'request_id', '-'),
        }
        for key in ('method', 'route', 'status', 'duration_ms', 'user_id'):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload['exc_info'] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _route_label():
    rule = request.url_rule
    return rule.rule if rule is not None else 'unmatched'


def _scrub(value):
    if isinstance(value, dict):
        return {k: ('[Filtered]' if _SENSITIVE_KEYS.search(str(k)) else _scrub(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def _sentry_before_send(event, hint):
    req = event.get('request') or {}
    req.pop('cookies', None)
    req.pop('data', None)
    req.pop('query_string', None)
    if 'headers' in req:
        req['headers'] = {k: v for k, v in req['headers'].items()
                          if not _SENSITIVE_KEYS.search(k)}
    if req:
        event['request'] = req
    if 'extra' in event:
        event['extra'] = _scrub(event['extra'])
    user = event.get('user')
    if user:
        event['user'] = {'id': user.get('id')} if user.get('id') else {}
    return event


def init_sentry(app):
    dsn = app.config.get('SENTRY_DSN')
    if not dsn or app.testing:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
    except ImportError:
        app.logger.warning("SENTRY_DSN is set but sentry-sdk is not installed")
        return False
    sentry_sdk.init(
        dsn=dsn,
        integrations=[FlaskIntegration()],
        environment=app.config.get('SENTRY_ENVIRONMENT') or os.environ.get('FLASK_ENV', 'production'),
        release=app.config.get('VERSION'),
        traces_sample_rate=app.config.get('SENTRY_TRACES_SAMPLE_RATE', 0.0),
        send_default_pii=False,
        max_request_body_size='never',
        before_send=_sentry_before_send,
    )
    app.logger.info("Sentry error reporting enabled")
    return True


def init_observability(app):
    """Wire request IDs, request logging, metrics and Sentry into the app."""
    request_filter = RequestIdFilter()
    app.logger.addFilter(request_filter)
    for handler in app.logger.handlers:
        handler.addFilter(request_filter)
    if app.config.get('LOG_FORMAT') == 'json':
        stream = logging.StreamHandler()
        stream.setFormatter(JsonFormatter())
        stream.addFilter(request_filter)
        app.logger.handlers = [stream]
        app.logger.setLevel(logging.INFO)

    sentry_on = init_sentry(app)
    metrics = _get_metrics()
    request_log = logging.getLogger('ngo.requests')
    request_log.addFilter(request_filter)
    if app.config.get('LOG_FORMAT') == 'json' and not request_log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        handler.addFilter(request_filter)
        request_log.addHandler(handler)
        request_log.setLevel(logging.INFO)
        request_log.propagate = False

    @app.before_request
    def _start_request():
        incoming = request.headers.get(REQUEST_ID_HEADER, '')
        g.request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        g.request_started = time.perf_counter()
        if metrics:
            metrics['in_progress'].inc()
            g.metrics_in_progress = True
        if sentry_on:
            import sentry_sdk
            sentry_sdk.set_tag('request_id', g.request_id)

    @app.after_request
    def _finish_request(response):
        request_id = g.get('request_id')
        if request_id:
            response.headers[REQUEST_ID_HEADER] = request_id
        started = g.get('request_started')
        if started is not None and request.path != '/metrics':
            duration = time.perf_counter() - started
            route = _route_label()
            if metrics:
                metrics['requests'].labels(method=request.method, route=route,
                                           status=str(response.status_code)).inc()
                metrics['latency'].labels(method=request.method, route=route).observe(duration)
            if request.path.startswith('/api/'):
                user = g.get('current_user')
                request_log.info(
                    '%s %s %s %.1fms', request.method, route, response.status_code, duration * 1000,
                    extra={'method': request.method, 'route': route, 'status': response.status_code,
                           'duration_ms': round(duration * 1000, 1),
                           'user_id': getattr(user, 'id', None)})
        return response

    @app.teardown_request
    def _teardown_request(exc):
        if g.pop('metrics_in_progress', False) and metrics:
            metrics['in_progress'].dec()
        if exc is not None and metrics:
            try:
                metrics['exceptions'].labels(route=_route_label()).inc()
            except RuntimeError:
                pass

    @app.route('/metrics')
    def prometheus_metrics():
        token = app.config.get('METRICS_TOKEN')
        if not token or prometheus_client is None:
            return jsonify({'message': 'Not found'}), 404
        supplied = request.headers.get('Authorization', '')
        if not secrets.compare_digest(supplied.encode(), f'Bearer {token}'.encode()):
            return jsonify({'message': 'Unauthorized'}), 401
        if os.environ.get('PROMETHEUS_MULTIPROC_DIR'):
            registry = CollectorRegistry()
            prometheus_multiprocess.MultiProcessCollector(registry)
        else:
            registry = prometheus_client.REGISTRY
        return Response(prometheus_client.generate_latest(registry),
                        mimetype=prometheus_client.CONTENT_TYPE_LATEST)
