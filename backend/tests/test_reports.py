# backend/tests/test_reports.py
from datetime import date, timedelta

import pytest

from tests.conftest import account_id, balanced_lines

TB_URL = '/api/v1/reports/trial-balance'


def test_trial_balance_only_posted_entries_up_to_date(client, login, create_entry):
    headers = login()
    today = date.today()
    revenue = balanced_lines(1000, '1111', '4100')
    create_entry(balanced_lines(1000, '1111', '4100'), today - timedelta(days=5), post=True, headers=headers)
    create_entry(balanced_lines(500, '1111', '4100'), today - timedelta(days=1), post=False, headers=headers)
    create_entry(balanced_lines(300, '1111', '4100'), today + timedelta(days=10), post=True, headers=headers)

    data = client.get(f'{TB_URL}?as_of_date={today.isoformat()}', headers=headers).get_json()
    by_code = {a['account_code']: a for a in data['all_accounts']}
    assert by_code['1111']['debit_amount'] == 1000      # unposted 500 and future 300 excluded
    assert by_code['4100']['credit_amount'] == 1000
    assert data['summary']['total_debit'] == data['summary']['total_credit'] == 1000
    assert data['summary']['is_balanced'] is True

    later = (today + timedelta(days=30)).isoformat()
    data = client.get(f'{TB_URL}?as_of_date={later}', headers=headers).get_json()
    assert data['summary']['total_debit'] == 1300         # future entry now in range, unposted never


def test_trial_balance_keeps_deactivated_account_with_balance(client, login, create_entry):
    headers = login()
    create_entry(balanced_lines(200), post=True, headers=headers)
    client.put(f"/api/v1/accounts/{account_id('5410')}", headers=headers, json={'is_active': False})
    data = client.get(TB_URL, headers=headers).get_json()
    assert data['summary']['is_balanced'] is True and data['summary']['total_debit'] == 200


def test_trial_balance_requires_permission(client, login):
    assert client.get(TB_URL).status_code == 401
    assert client.get(TB_URL, headers=login('clerk')).status_code == 403


@pytest.mark.parametrize('export_format', ['csv', 'excel'])
def test_trial_balance_export_matches_report(client, login, create_entry, export_format):
    import io
    import pandas as pd
    create_entry(balanced_lines(250), post=True)
    headers = login('auditor')
    report = client.get('/api/v1/reports/trial-balance', headers=headers).get_json()
    response = client.get(f'/api/v1/data-exchange/export/trial-balance?format={export_format}', headers=headers)
    assert response.status_code == 200, response.get_data(as_text=True)[:200]
    data = io.BytesIO(response.data)
    frame = pd.read_csv(data, encoding='utf-8-sig') if export_format == 'csv' else pd.read_excel(data)
    total = frame[frame['Account Name'] == 'TOTAL'].iloc[0]
    assert total['Debit'] == report['summary']['total_debit'] == 250
    assert total['Credit'] == report['summary']['total_credit'] == 250
    assert len(frame) == report['summary']['accounts_count'] + 1
