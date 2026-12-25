# backend/tests/test_errors_schemas.py
"""Phase 5: request schemas and the app-wide error handlers."""
import logging

import pytest

from services.posting_service import PostingError


@pytest.fixture
def broken_routes(app):
    """Endpoints that raise, registered once on this test's app."""
    def boom():
        raise RuntimeError('secret detail: SELECT * FROM users')

    def posting():
        raise PostingError('Period 2026-01 is closed; reopen it to post', 409)

    def duplicate():
        from models import db, Currency
        db.session.add(Currency(code='USD', name='Duplicate', symbol='$'))
        db.session.commit()

    app.add_url_rule('/api/v1/_test/boom', 'test_boom', boom)
    app.add_url_rule('/api/v1/_test/posting', 'test_posting', posting)
    app.add_url_rule('/api/v1/_test/duplicate', 'test_duplicate', duplicate)
    return app


def test_unhandled_error_hides_details_and_gives_a_request_id(broken_routes, client, caplog):
    with caplog.at_level(logging.ERROR):
        response = client.get('/api/v1/_test/boom', headers={'X-Request-ID': 'trace-12345678'})
    assert response.status_code == 500
    body = response.get_json()
    assert body['request_id'] == 'trace-12345678'
    assert 'secret detail' not in response.get_data(as_text=True)
    # ...but the log has the traceback for the operator
    assert 'RuntimeError' in caplog.text and 'trace-12345678' in caplog.text


def test_domain_errors_keep_their_status_and_message(broken_routes, client):
    response = client.get('/api/v1/_test/posting')
    assert response.status_code == 409
    assert response.get_json()['message'].startswith('Period 2026-01 is closed')


def test_integrity_errors_become_409(broken_routes, client):
    response = client.get('/api/v1/_test/duplicate')
    assert response.status_code == 409
    assert 'UNIQUE' not in response.get_data(as_text=True)


def test_http_errors_keep_their_code(client):
    assert client.get('/api/v1/no-such-endpoint').status_code == 404


def test_asset_schema_rejects_bad_input(client, login):
    admin = login('admin')
    response = client.post('/api/v1/assets', headers=admin, json={
        'name': '', 'purchase_date': 'yesterday', 'purchase_cost': 'a lot', 'useful_life_years': 0})
    assert response.status_code == 400
    errors = response.get_json()['errors']
    assert {'name', 'purchase_date', 'purchase_cost', 'useful_life_years'} <= set(errors)

    ok = client.post('/api/v1/assets', headers=admin, json={
        'name': 'Desk', 'purchase_date': '2026-01-01', 'purchase_cost': '250.50', 'useful_life_years': '5',
        'display_only': 'ignored'})
    assert ok.status_code == 201, ok.get_json()

    # Updating cannot change the cost, and ignores the fields it does not own
    asset_id = ok.get_json()['id']
    update = client.put(f'/api/v1/assets/{asset_id}', headers=admin, json={'purchase_cost': 1, 'name': 'Desk 2'})
    assert update.status_code == 200
    assert client.get(f'/api/v1/assets/{asset_id}', headers=admin).get_json()['purchase_cost'] == 250.5


def test_two_factor_schemas_reject_unknown_and_malformed_fields(client, login):
    headers = login('admin')
    assert client.post('/api/v1/auth/2fa/enable', json={'code': 'abc'}, headers=headers).status_code == 400
    assert client.post('/api/v1/auth/2fa/enable', json={'code': '123456', 'extra': 1},
                       headers=headers).status_code == 400
    response = client.post('/api/v1/auth/login/2fa', json={'mfa_token': 'x' * 20})
    assert response.status_code == 400 and 'code' in response.get_json()['errors']
    role = client.get('/api/v1/users/roles', headers=headers).get_json()['roles'][0]
    assert client.put(f"/api/v1/users/roles/{role['id']}/two-factor", json={'required': 'yes'},
                      headers=headers).status_code == 400
