# backend/tests/test_observability.py
"""Phase 5: request IDs, request logs, Prometheus metrics, Sentry scrubbing."""
import logging

from utils.observability import _sentry_before_send

METRICS_AUTH = {'Authorization': 'Bearer testing-metrics-token'}


def test_every_response_has_a_request_id(client):
    response = client.get('/health')
    generated = response.headers.get('X-Request-ID')
    assert generated and len(generated) >= 8

    echoed = client.get('/health', headers={'X-Request-ID': 'edge-abc123456'})
    assert echoed.headers['X-Request-ID'] == 'edge-abc123456'

    # Anything that is not a short token (log forging, oversized values) is replaced
    for bad in ('id with spaces "quoted"', 'a' * 200, '<script>'):
        unsafe = client.get('/health', headers={'X-Request-ID': bad})
        assert unsafe.headers['X-Request-ID'] != bad


def test_metrics_need_the_metrics_token(app, client, login):
    assert client.get('/metrics').status_code == 401
    assert client.get('/metrics', headers={'Authorization': 'Bearer wrong'}).status_code == 401

    client.get('/api/v1/accounts', headers=login('admin'))
    response = client.get('/metrics', headers=METRICS_AUTH)
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert 'ngo_http_requests_total' in text
    assert 'ngo_http_request_duration_seconds_bucket' in text
    # Routes are labelled by template, never by raw URL
    assert 'route="/api/v1/accounts"' in text


def test_metrics_are_off_without_a_token(app, client):
    app.config['METRICS_TOKEN'] = None
    assert client.get('/metrics', headers=METRICS_AUTH).status_code == 404


def test_request_log_has_route_status_and_no_secrets(client, login, caplog):
    headers = login('admin')
    with caplog.at_level(logging.INFO, logger='ngo.requests'):
        client.get('/api/v1/accounts?search=secret-term', headers=headers)
    records = [r for r in caplog.records if r.name == 'ngo.requests']
    assert records, 'no request log line'
    record = records[-1]
    assert record.route == '/api/v1/accounts' and record.status == 200
    assert record.request_id != '-'
    text = caplog.text
    assert headers['Authorization'].split()[1] not in text
    assert 'secret-term' not in text


def test_sentry_events_are_scrubbed():
    event = {
        'request': {
            'url': 'https://x/api/v1/auth/login',
            'headers': {'Authorization': 'Bearer abc', 'Cookie': 'access_token_cookie=abc',
                        'X-CSRF-TOKEN': 'abc', 'User-Agent': 'pytest'},
            'cookies': {'access_token_cookie': 'abc'},
            'data': {'password': 'hunter2'},
            'query_string': 'token=abc',
        },
        'extra': {'mfa_token': 'abc', 'amount': 10},
        'user': {'id': 7, 'email': 'someone@example.org', 'ip_address': '1.2.3.4'},
    }
    cleaned = _sentry_before_send(event, None)
    flat = repr(cleaned)
    assert 'abc' not in flat and 'hunter2' not in flat and 'someone@' not in flat
    assert cleaned['request']['headers'] == {'User-Agent': 'pytest'}
    assert cleaned['extra']['amount'] == 10
    assert cleaned['user'] == {'id': 7}
