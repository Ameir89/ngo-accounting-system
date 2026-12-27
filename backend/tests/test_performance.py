# backend/tests/test_performance.py
"""Phase 5 (G30): batched queries give the same numbers as the per-row ones,
and list/report endpoints run a number of queries that does not grow with the data.

Timings at 100k lines are measured by scripts/benchmark_reports.py (docs/performance.md).
"""
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import event

from models import db, Account, AccountType, Donor, Grant, GrantStatus, Project
from services.actuals_service import grant_actual, grant_actuals
from tests.conftest import balanced_lines


@pytest.fixture
def login(login):
    """One login per user for the whole test (the login endpoint is rate limited)."""
    cache = {}

    def _login(username='admin'):
        if username not in cache:
            cache[username] = login(username)
        return cache[username]
    return _login


@contextmanager
def count_queries():
    counter = {'n': 0}

    def _count(*_args, **_kwargs):
        counter['n'] += 1
    event.listen(db.engine, 'before_cursor_execute', _count)
    try:
        yield counter
    finally:
        event.remove(db.engine, 'before_cursor_execute', _count)


def test_grant_actuals_match_grant_actual(app, create_entry):
    donor = Donor(name='D')
    shared = Project(code='CC1-P002', name='Shared', cost_center_id=1)
    db.session.add_all([donor, shared])
    db.session.flush()
    project_one = Project.query.filter_by(code='CC1-P001').one()
    sole = Grant(grant_number='G1', title='Sole', donor_id=donor.id, project_id=project_one.id, amount=1000,
                 currency_id=1, start_date=date(2026, 1, 1), end_date=date(2026, 6, 30), status=GrantStatus.ACTIVE)
    first = Grant(grant_number='G2', title='Shared A', donor_id=donor.id, project_id=shared.id, amount=1000,
                  currency_id=1, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status=GrantStatus.ACTIVE)
    second = Grant(grant_number='G3', title='Shared B', donor_id=donor.id, project_id=shared.id, amount=1000,
                   currency_id=1, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status=GrantStatus.ACTIVE)
    db.session.add_all([sole, first, second])
    db.session.commit()

    # Untagged project lines (count only for the sole grant, and only inside its period), tagged lines
    create_entry(balanced_lines(10, project_id=project_one.id), entry_date=date(2026, 2, 1), post=True)
    create_entry(balanced_lines(40, project_id=project_one.id), entry_date=date(2026, 8, 1), post=True)
    create_entry(balanced_lines(20, project_id=project_one.id, grant_id=sole.id), entry_date=date(2026, 3, 1), post=True)
    create_entry(balanced_lines(30, project_id=shared.id), entry_date=date(2026, 2, 1), post=True)
    create_entry(balanced_lines(50, project_id=shared.id, grant_id=first.id), entry_date=date(2026, 2, 1), post=True)

    grants = [sole, first, second]
    batched = grant_actuals(grants)
    assert batched == {g.id: grant_actual(g) for g in grants}
    assert (float(batched[sole.id]), float(batched[first.id]), float(batched[second.id])) == (30.0, 50.0, 0.0)


def test_dashboard_revenue_trend_is_not_inflated(client, login, create_entry):
    """The monthly revenue query used to join lines with every account (a
    cartesian product): the trend was multiplied by the number of accounts."""
    db.session.add(Account(code='4200', name='Other revenue', account_type=AccountType.REVENUE))
    db.session.commit()
    today = date.today()
    create_entry(balanced_lines(75, debit_code='1111', credit_code='4100'), entry_date=today, post=True)

    data = client.get(f'/api/v1/dashboard/overview?start_date={today.replace(day=1)}&end_date={today}',
                      headers=login('admin')).get_json()
    revenue = data['revenue_analysis']
    assert revenue['total_revenue'] == 75.0
    assert sum(point['amount'] for point in revenue['revenue_trend']) == 75.0
    # The cash trend ends at today's balance, oldest month first
    trend = data['cash_position']['cash_flow_trend']
    assert len(trend) == 12 and trend[-1]['month'] == f'{today:%Y-%m}'
    assert trend[-1]['balance'] == data['cash_position']['total_cash']


def _queries_for(client, headers, url):
    client.get(url, headers=headers)  # warm caches
    with count_queries() as counter:
        assert client.get(url, headers=headers).status_code == 200
    return counter['n']


def test_list_and_report_queries_do_not_grow_with_rows(client, login, create_entry):
    admin = login('admin')
    urls = ['/api/v1/journal-entries?per_page=50', '/api/v1/reports/grant-utilization',
            '/api/v1/reports/project-financial-summary', '/api/v1/dashboard/overview']
    donor = Donor(name='D2')
    db.session.add(donor)
    db.session.flush()

    def add_grants(numbers):
        for number in numbers:
            project = Project(code=f'CC1-X{number}', name=f'P{number}', cost_center_id=1)
            db.session.add(project)
            db.session.flush()
            db.session.add(Grant(grant_number=f'GX{number}', title='G', donor_id=donor.id, project_id=project.id,
                                 amount=100, currency_id=1, start_date=date(2026, 1, 1),
                                 end_date=date(2026, 12, 31), status=GrantStatus.ACTIVE))
        db.session.commit()

    add_grants(range(1))
    for _ in range(2):
        create_entry(post=True)
    small = {url: _queries_for(client, admin, url) for url in urls}
    for _ in range(8):
        create_entry(post=True)
    add_grants(range(1, 6))
    large = {url: _queries_for(client, admin, url) for url in urls}
    assert large == small


def test_dashboard_overview_cache_shares_results_for_its_lifetime(app, client, login):
    """Phase 6 load test: the overview is cached org-wide for DASHBOARD_CACHE_SECONDS."""
    from utils import ttl_cache
    calls = []
    assert ttl_cache.cached('k', 0, lambda: calls.append(1) or len(calls)) == 1   # disabled: always computes
    assert ttl_cache.cached('k', 0, lambda: calls.append(1) or len(calls)) == 2
    ttl_cache.clear()
    assert ttl_cache.cached('k', 60, lambda: 'first') == 'first'
    assert ttl_cache.cached('k', 60, lambda: 'second') == 'first'                  # within the lifetime

    headers = login('admin')
    app.config['DASHBOARD_CACHE_SECONDS'] = 60
    try:
        ttl_cache.clear()
        first = client.get('/api/v1/dashboard/overview', headers=headers)
        assert first.status_code == 200
        assert client.get('/api/v1/dashboard/overview', headers=headers).get_json() == first.get_json()
    finally:
        app.config['DASHBOARD_CACHE_SECONDS'] = 0
        ttl_cache.clear()
