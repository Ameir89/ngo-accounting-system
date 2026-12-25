# backend/tests/test_depreciation_tasks.py
"""Phase 5 (G21): depreciation into the ledger and the scheduled jobs."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from models import (db, Account, AccountType, AuditLog, DepreciationEntry, Donor, FixedAsset,
                    Grant, GrantStatus, JournalEntry, OrganizationSettings)

RUN = '/api/v1/assets/depreciation/run'


@pytest.fixture
def depreciation_accounts(app):
    db.session.add_all([
        Account(code='1211', name='Office Equipment', account_type=AccountType.ASSET),
        Account(code='1220', name='Accumulated Depreciation', account_type=AccountType.ASSET, is_contra=True),
        Account(code='5500', name='Depreciation Expense', account_type=AccountType.EXPENSE),
    ])
    db.session.commit()
    return {a.code: a.id for a in Account.query.filter(Account.code.in_(['1211', '1220', '5500']))}


def _asset(client, headers, **overrides):
    payload = {'name': 'Laptop', 'purchase_date': '2026-01-10', 'purchase_cost': 1200,
               'useful_life_years': 1, 'salvage_value': 0, **overrides}
    response = client.post('/api/v1/assets', json=payload, headers=headers)
    assert response.status_code == 201, response.get_json()
    return db.session.get(FixedAsset, response.get_json()['id'])


def test_monthly_run_charges_once_and_waits_for_approval(client, login, depreciation_accounts):
    admin = login('admin')
    asset = _asset(client, admin, asset_account_id=depreciation_accounts['1211'])

    preview = client.get('/api/v1/assets/depreciation/preview?period=2026-01', headers=admin).get_json()
    assert preview['assets'][0]['status'] == 'due' and preview['total'] == 100.0

    first = client.post(RUN, json={'period': '2026-01'}, headers=admin)
    assert first.status_code == 201, first.get_json()
    body = first.get_json()
    assert body['assets_charged'] == 1 and body['total'] == 100.0
    assert body['posted'] is False  # auto-posting is off by default
    entry = db.session.get(JournalEntry, body['entry_id'])
    assert entry.status == 'submitted' and entry.source == 'depreciation'
    assert entry.entry_date == date(2026, 1, 31)
    debit = next(l for l in entry.lines if l.debit_amount > 0)
    credit = next(l for l in entry.lines if l.credit_amount > 0)
    assert (debit.account.code, credit.account.code) == ('5500', '1220')
    db.session.refresh(asset)
    assert asset.accumulated_depreciation == Decimal('100.00')

    # Re-running the month (a retried job) does nothing
    again = client.post(RUN, json={'period': '2026-01'}, headers=admin)
    assert again.status_code == 200 and again.get_json()['assets_charged'] == 0
    assert DepreciationEntry.query.count() == 1

    # Not before the purchase month, not in the future
    assert client.post(RUN, json={'period': '2025-12'}, headers=admin).get_json()['assets_charged'] == 0
    future = date.today().replace(day=1) + timedelta(days=40)
    assert client.post(RUN, json={'period': f'{future:%Y-%m}'}, headers=admin).status_code == 400


def test_charge_is_capped_at_salvage_value(client, login, depreciation_accounts):
    admin = login('admin')
    asset = _asset(client, admin, purchase_cost=1000, salvage_value=100)  # 75 a month
    asset.accumulated_depreciation = Decimal('870.00')  # 30 left above salvage
    db.session.commit()

    body = client.post(RUN, json={'period': '2026-01'}, headers=admin).get_json()
    assert body['total'] == 30.0
    db.session.refresh(asset)
    assert asset.net_book_value == Decimal('100.00')
    assert client.post(RUN, json={'period': '2026-02'}, headers=admin).get_json()['assets_charged'] == 0


def test_auto_post_setting_posts_the_entry(client, login, depreciation_accounts):
    admin = login('admin')
    OrganizationSettings.query.first().auto_post_depreciation = True
    db.session.commit()
    _asset(client, admin)
    body = client.post(RUN, json={'period': '2026-01'}, headers=admin).get_json()
    assert body['posted'] is True
    assert db.session.get(JournalEntry, body['entry_id']).is_posted


def test_asset_without_usable_accounts_is_reported_not_charged(client, login, app):
    admin = login('admin')
    _asset(client, admin)  # no 1220/5500 in this chart and none on the asset
    preview = client.get('/api/v1/assets/depreciation/preview?period=2026-01', headers=admin).get_json()
    assert preview['assets'][0]['status'] == 'blocked'
    body = client.post(RUN, json={'period': '2026-01'}, headers=admin).get_json()
    assert body['assets_charged'] == 0 and len(body['skipped']) == 1


def test_asset_accounts_are_validated(client, login, depreciation_accounts):
    admin = login('admin')
    wrong = client.post('/api/v1/assets', json={
        'name': 'X', 'purchase_date': '2026-01-01', 'purchase_cost': 100, 'useful_life_years': 2,
        'depreciation_expense_account_id': depreciation_accounts['1220']}, headers=admin)
    assert wrong.status_code == 400
    salvage = client.post('/api/v1/assets', json={
        'name': 'X', 'purchase_date': '2026-01-01', 'purchase_cost': 100, 'useful_life_years': 2,
        'salvage_value': 100}, headers=admin)
    assert salvage.status_code == 400


def test_discarding_an_unposted_run_undoes_it(client, login, depreciation_accounts):
    admin = login('admin')
    asset = _asset(client, admin)
    entry_id = client.post(RUN, json={'period': '2026-01'}, headers=admin).get_json()['entry_id']

    response = client.delete(f'/api/v1/assets/depreciation/entries/{entry_id}', headers=admin)
    assert response.status_code == 200
    db.session.refresh(asset)
    assert asset.accumulated_depreciation == Decimal('0.00')
    assert DepreciationEntry.query.count() == 0
    assert client.post(RUN, json={'period': '2026-01'}, headers=admin).get_json()['assets_charged'] == 1


def test_clerk_cannot_run_depreciation(client, login, depreciation_accounts):
    assert client.post(RUN, json={'period': '2026-01'}, headers=login('clerk')).status_code == 403


# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------

@pytest.fixture
def celery(app):
    from celery_app import make_celery
    return make_celery(app)


def test_beat_schedule_has_the_jobs_and_never_deletes_audit_logs(celery):
    schedule = celery.conf.beat_schedule
    assert {'monthly-depreciation', 'daily-backup', 'auth-state-cleanup', 'grant-expiry-alerts'} <= set(schedule)
    assert not any('audit' in job['task'] for job in schedule.values())
    assert celery.conf.task_always_eager is True  # tests run tasks inline


def test_depreciation_task_runs_in_app_context(client, login, depreciation_accounts, celery):
    import tasks
    _asset(client, login('admin'))
    result = tasks.monthly_depreciation.delay('2026-01').get()
    assert result['assets_charged'] == 1
    assert tasks.monthly_depreciation.delay('2026-01').get()['assets_charged'] == 0


def test_cleanup_task_removes_only_expired_state(client, login, celery):
    import tasks
    login('admin')
    result = tasks.cleanup_auth_state.delay().get()
    assert set(result) == {'auth_rows', 'revoked_tokens'}
    # The live session survives
    assert client.get('/api/v1/auth/me', headers=login('admin')).status_code == 200


def test_grant_expiry_alert_is_sent_once_per_threshold(app, celery):
    import tasks
    donor = Donor(name='Donor A')
    db.session.add(donor)
    db.session.flush()
    today = date(2026, 6, 1)
    db.session.add_all([
        Grant(grant_number='G-SOON', title='Ends soon', donor_id=donor.id, amount=1000, currency_id=1,
              start_date=date(2026, 1, 1), end_date=today + timedelta(days=5), status=GrantStatus.ACTIVE),
        Grant(grant_number='G-LATER', title='Ends later', donor_id=donor.id, amount=1000, currency_id=1,
              start_date=date(2026, 1, 1), end_date=today + timedelta(days=90), status=GrantStatus.ACTIVE),
    ])
    db.session.commit()

    assert tasks.run_grant_expiry_alerts(today)['alerts'] == 1
    assert tasks.run_grant_expiry_alerts(today)['alerts'] == 0
    assert AuditLog.query.filter_by(action='GRANT_EXPIRY_ALERT').count() == 1
