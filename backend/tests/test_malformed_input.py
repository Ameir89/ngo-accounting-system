# backend/tests/test_malformed_input.py
"""Malformed input is the caller's mistake: 400, never 500 (Phase 9).

The sweep sends every API route (ids = 1) a query with invalid dates and
numbers, a JSON body that is not an object, and a body whose usual fields
hold garbage. Before Phase 9 it found 41 routes answering 500.
"""
import re
from utils.clock import utcnow
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from werkzeug.security import generate_password_hash

from models import AuditLog, Role, User, db
from tests.conftest import PASSWORD
from utils.query_params import InputError, parse_date, parse_decimal

BAD_QUERY = {key: 'not-a-date' for key in ('start_date', 'end_date', 'as_of_date', 'date', 'period_start',
                                            'period_end', 'from_date', 'to_date', 'conversion_date')}
BAD_QUERY.update({key: 'abc' for key in ('page', 'per_page', 'limit', 'year', 'month', 'days', 'amount',
                                          'account_id', 'project_id', 'grant_id', 'donor_id', 'currency_id')})
BAD_BODY = {key: 'not-a-date' for key in ('date', 'entry_date', 'start_date', 'end_date', 'rate_date',
                                           'as_of_date', 'invoice_date', 'due_date', 'payment_date',
                                           'purchase_date', 'conversion_date', 'period_start', 'period_end')}
BAD_BODY.update({key: 'abc' for key in ('amount', 'rate', 'total_amount', 'quantity', 'unit_price',
                                         'purchase_cost', 'salvage_value', 'useful_life_years', 'exchange_rate',
                                         'value', 'from_currency_id', 'to_currency_id', 'account_id', 'donor_id',
                                         'currency_id', 'project_id', 'grant_id')})
BAD_BODY.update({'name': 'x', 'code': 'XYZ', 'username': 'x', 'email': 'x@example.org', 'lines': 'abc'})


def test_no_route_answers_500_to_malformed_input(app, client, login):
    # A separate administrator: the sweep resets, locks and logs out user 1
    # (the "admin" account) along the way.
    db.session.add(User(username='sweeper', email='sweeper@test.org', password=generate_password_hash(PASSWORD),
                        first_name='Sweep', last_name='Test',
                        role_id=Role.query.filter_by(name='Administrator').one().id))
    db.session.commit()
    logins = iter(range(1, 250))
    headers = login('sweeper')
    failures, checked = [], 0
    for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        if not rule.rule.startswith('/api/v1') or '/auth/' in rule.rule:
            continue  # the auth routes are rate limited and covered by their own tests
        url = re.sub(r'<(?:int:)?[a-z_]+>', '1', rule.rule)
        for method in sorted(rule.methods - {'HEAD', 'OPTIONS', 'DELETE'}):
            cases = [('query', {'query_string': BAD_QUERY})] if method == 'GET' else [
                ('no body', {}), ('list body', {'json': [1]}), ('bad values', {'json': BAD_BODY})]
            for name, kwargs in cases:
                status = client.open(url, method=method, headers=headers, **kwargs).status_code
                db.session.rollback()
                if status == 401:
                    # An earlier route (log out everywhere, password change, ...)
                    # ended the session: sign in again and resend.
                    headers = login('sweeper', ip=f'10.9.{next(logins)}.1')
                    status = client.open(url, method=method, headers=headers, **kwargs).status_code
                    db.session.rollback()
                checked += status != 401
                if status == 500:  # 503 = a service this test setup lacks (pg_dump)
                    failures.append(f'{status} {method} {rule.rule} ({name})')
    assert failures == []
    assert checked > 300  # the sweep really reached the routes


def test_a_json_body_must_be_an_object(client, login):
    headers = login()
    for body in ([1, 2], 'text', 42):
        response = client.post('/api/v1/accounts', json=body, headers=headers)
        assert response.status_code == 400
        assert response.get_json()['message'] == 'The request body must be a JSON object'


def test_invalid_dates_and_numbers_get_a_clear_400(client, login):
    headers = login()
    response = client.get('/api/v1/currencies/1/exchange-rates', headers=headers,
                          query_string={'start_date': '31/12/2026'})
    assert response.status_code == 400 and 'YYYY-MM-DD' in response.get_json()['message']
    response = client.post('/api/v1/currencies/convert', headers=headers,
                           json={'amount': 'ten', 'from_currency_id': 1, 'to_currency_id': 2})
    assert response.status_code == 400 and response.get_json()['message'] == 'Invalid amount: a number is required'
    response = client.post('/api/v1/currencies/2/exchange-rates', headers=headers,
                           json={'rate': 'abc', 'rate_date': '2026-12-01'})
    assert response.status_code == 400


def test_parse_helpers():
    assert parse_date('2026-12-27') == date(2026, 12, 27)
    assert parse_date(date(2026, 1, 2)) == date(2026, 1, 2)
    assert parse_date(datetime(2026, 1, 2, 10, 0)) == date(2026, 1, 2)
    for bad in ('2026-13-01', '27/12/2026', '', None, 'abc'):
        with pytest.raises(InputError, match='YYYY-MM-DD'):
            parse_date(bad, 'as_of_date')
    assert parse_decimal('12.50') == Decimal('12.50') and parse_decimal(3) == Decimal(3)
    for bad in ('abc', '', None, True, 'NaN', 'Infinity'):
        with pytest.raises(InputError):
            parse_decimal(bad)
    assert issubclass(InputError, ValueError)  # existing "except ValueError" blocks still catch it


def _log(user_id, when, action='UPDATE'):
    db.session.add(AuditLog(user_id=user_id, action=action, table_name='accounts', record_id=1, timestamp=when))
    db.session.commit()


def test_user_activity_summary_works_when_there_is_activity(client, login):
    """It answered 500 whenever the user had activity (func.date gives a string on SQLite)."""
    headers = login()
    _log(1, utcnow() - timedelta(hours=1))
    response = client.get('/api/v1/audit/user-activity/1', headers=headers)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['activity_summary']['most_active_day'] == date.today().isoformat() \
        or response.get_json()['activity_summary']['most_active_day'] is not None


def test_user_activity_end_date_includes_the_whole_day(client, login):
    headers = login()
    _log(1, datetime(2026, 6, 30, 15, 0), action='MARKER')
    response = client.get('/api/v1/users/1/activity', headers=headers,
                          query_string={'start_date': '2026-06-30', 'end_date': '2026-06-30', 'action_type': 'MARKER'})
    assert response.status_code == 200
    assert [a['action'] for a in response.get_json()['activities']] == ['MARKER']
