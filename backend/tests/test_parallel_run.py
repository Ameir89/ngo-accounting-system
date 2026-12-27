# backend/tests/test_parallel_run.py
"""Parallel run (Phase 6): the legacy trial balance is reconciled with ours, account by account."""
import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from services.parallel_run_service import (ParallelRunError, compare, parse_amount,
                                           parse_legacy_trial_balance)
from tests.conftest import balanced_lines

URL = '/api/v1/data-exchange/parallel-run/compare'


def _upload(client, headers, csv_text, as_of=None, mapping=None, **form):
    data = {'legacy_file': (io.BytesIO(csv_text.encode('utf-8')), 'legacy_tb.csv'),
            'as_of_date': (as_of or date.today()).isoformat(), **form}
    if mapping is not None:
        data['mapping_file'] = (io.BytesIO(mapping.encode('utf-8')), 'mapping.csv')
    return client.post(URL, headers=headers, data=data, content_type='multipart/form-data')


@pytest.mark.parametrize('raw, expected', [
    ('1,234.50', '1234.50'), ('(100.00)', '-100.00'), ('100-', '-100'), ('', '0'), ('-', '0'), (12.5, '12.5'),
])
def test_amounts_in_legacy_formats(raw, expected):
    assert parse_amount(raw) == Decimal(expected)


def test_bad_amount_names_the_row():
    with pytest.raises(ParallelRunError, match='Row 3 \\(4100\\)'):
        parse_legacy_trial_balance(b'code,debit,credit\n1111,10,0\n4100,0,ten\n', 'tb.csv')


def test_balance_column_totals_row_and_excel_codes_are_handled():
    workbook = Workbook()
    workbook.active.append(['Account Code', 'Account Name', 'Balance'])
    workbook.active.append([1111.0, 'Bank', 250])
    workbook.active.append(['4100', 'Revenue', '(250.00)'])
    workbook.active.append(['Total', '', 0])
    buffer = io.BytesIO()
    workbook.save(buffer)
    legacy = parse_legacy_trial_balance(buffer.getvalue(), 'tb.xlsx')
    assert legacy == {'1111': {'name': 'Bank', 'balance': Decimal('250')},
                      '4100': {'name': 'Revenue', 'balance': Decimal('-250.00')}}


def test_missing_columns_are_explained():
    with pytest.raises(ParallelRunError, match='account code column'):
        parse_legacy_trial_balance(b'foo,bar\n1,2\n', 'tb.csv')
    with pytest.raises(ParallelRunError, match='debit and credit'):
        parse_legacy_trial_balance(b'code,amount\n1,2\n', 'tb.csv')
    with pytest.raises(ParallelRunError, match='.csv or .xlsx'):
        parse_legacy_trial_balance(b'x', 'tb.pdf')


def test_compare_classifies_and_respects_tolerance():
    legacy = {'1111': {'name': 'Bank', 'balance': Decimal('100.004')},
              '4100': {'name': 'Rev', 'balance': Decimal('-90')},
              '9999': {'name': 'Old suspense', 'balance': Decimal('-10')}}
    system = {'1111': {'name': 'Bank', 'balance': Decimal('100')},
              '4100': {'name': 'Rev', 'balance': Decimal('-100')},
              '5410': {'name': 'Supplies', 'balance': Decimal('0')}}
    result = compare(legacy, system)
    status = {row['account_code']: row['status'] for row in result['rows']}
    assert status == {'1111': 'matched', '4100': 'different', '9999': 'missing_in_system'}  # zero 5410 not listed
    assert result['summary']['ok'] is False and result['summary']['system_net'] == '0.00'
    difference = next(r for r in result['rows'] if r['account_code'] == '4100')['difference']
    assert difference == '-10.00'  # system minus legacy


def test_month_end_reconciliation_end_to_end(client, login, create_entry):
    headers = login('admin')
    month_end = date.today() - timedelta(days=1)
    create_entry(balanced_lines(1000, '1111', '4100'), month_end - timedelta(days=3), post=True, headers=headers)
    create_entry(balanced_lines(200, '5410', '1111'), month_end, post=True, headers=headers)
    create_entry(balanced_lines(999, '5410', '1111'), month_end, post=False, headers=headers)   # unposted: ignored
    create_entry(balanced_lines(50, '5410', '1111'), date.today(), post=True, headers=headers)  # after the date

    legacy = 'Account Code,Account Name,Debit,Credit\n1111,Bank,800.00,\n4100,Grant revenue,,"1,000.00"\n5410,Supplies,200,\n'
    response = _upload(client, headers, legacy, as_of=month_end)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body['summary']['ok'] is True and body['summary']['matched'] == 3

    # A difference in the legacy books is reported, never hidden
    response = _upload(client, headers, legacy.replace('200,', '210,'), as_of=month_end)
    summary = response.get_json()['summary']
    assert summary['ok'] is False and summary['different'] == 1 and summary['legacy_net'] == '10.00'


def test_mapping_merges_legacy_codes_into_one_account(client, login, create_entry):
    headers = login('admin')
    create_entry(balanced_lines(300, '1111', '4100'), date.today(), post=True, headers=headers)
    legacy = 'code,balance\nB-01,100\nB-02,200\nR-1,-300\n'
    mapping = 'legacy_code,system_code\nB-01,1111\nB-02,1111\nR-1,4100\n'
    body = _upload(client, headers, legacy, mapping=mapping).get_json()
    assert body['summary']['ok'] is True
    bank = next(r for r in body['rows'] if r['account_code'] == '1111')
    assert bank['legacy_codes'] == ['B-01', 'B-02'] and bank['legacy_balance'] == '300.00'


def test_excel_workbook_has_reconciliation_and_sign_off(client, login, create_entry):
    headers = login('admin')
    create_entry(balanced_lines(75, '1111', '4100'), date.today(), post=True, headers=headers)
    response = _upload(client, headers, 'code,balance\n1111,75\n4100,-70\n', format='excel')
    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    assert workbook.sheetnames == ['Summary', 'Reconciliation']
    labels = [row[0] for row in workbook['Summary'].iter_rows(values_only=True)]
    assert 'Internal auditor' in labels and 'Reviewed by (finance manager)' in labels
    statuses = [row[6] for row in workbook['Reconciliation'].iter_rows(min_row=2, values_only=True)]
    assert sorted(statuses) == ['different', 'matched']


def test_requests_are_validated_and_permissioned(client, login):
    headers = login('admin')
    assert client.post(URL, headers=headers, data={}, content_type='multipart/form-data').status_code == 400
    assert _upload(client, headers, 'code,balance\n1,1\n', as_of=None, tolerance='-1').status_code == 400
    response = client.post(URL, headers=headers, content_type='multipart/form-data',
                           data={'legacy_file': (io.BytesIO(b'code,balance\n1,1\n'), 'tb.csv')})
    assert response.status_code == 400 and 'as_of_date' in response.get_json()['message']
    assert _upload(client, headers, 'foo\n1\n').status_code == 400
    assert client.post(URL).status_code == 401
