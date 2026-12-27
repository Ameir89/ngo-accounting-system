# backend/tests/test_journals.py
from datetime import date, timedelta

import pytest

from models import db, AuditLog, CostCenter, Currency, JournalEntry, JournalEntryLine, Project
from tests.conftest import account_id, balanced_lines, entry_payload

URL = '/api/v1/journal-entries'


# ---------------------------------------------------------------- create

def test_create_with_empty_optional_ids(client, login):
    response = client.post(URL, headers=login(), json=entry_payload(balanced_lines(cost_center_id='', project_id='')))
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body['total_debit'] == 100 and len(body['lines']) == 2
    assert body['is_posted'] is False and body['currency_code'] == 'USD'
    lines = JournalEntryLine.query.order_by(JournalEntryLine.line_number).all()
    assert [l.line_number for l in lines] == [1, 2]
    assert all(l.cost_center_id is None and l.project_id is None for l in lines)


def test_create_with_cost_center_and_project(client, login):
    cost_center, project = CostCenter.query.first().id, Project.query.first().id
    response = client.post(URL, headers=login(),
                           json=entry_payload(balanced_lines(cost_center_id=str(cost_center), project_id=project)))
    assert response.status_code == 201, response.get_json()
    assert {l.project_id for l in JournalEntryLine.query.all()} == {project}
    assert {l.cost_center_id for l in JournalEntryLine.query.all()} == {cost_center}


@pytest.mark.parametrize('lines, expected', [
    (lambda: balanced_lines()[:1], 'at least 2 lines'),
    (lambda: [{'account_id': account_id('5410'), 'debit_amount': 100},
              {'account_id': account_id('1111'), 'credit_amount': 90}], 'Total debits'),
    (lambda: [{'account_id': account_id('5410'), 'debit_amount': -100},
              {'account_id': account_id('1111'), 'credit_amount': -100}], 'negative'),
    (lambda: [{'account_id': account_id('5410'), 'debit_amount': 100, 'credit_amount': 100},
              {'account_id': account_id('1111'), 'credit_amount': 0}], 'both debit and credit'),
    (lambda: [{'account_id': 9999, 'debit_amount': 100},
              {'account_id': account_id('1111'), 'credit_amount': 100}], 'not found'),
    (lambda: [{'account_id': account_id('5410'), 'debit_amount': 100, 'project_id': 9999},
              {'account_id': account_id('1111'), 'credit_amount': 100}], 'project 9999 not found'),
    (lambda: [{'account_id': account_id('5410'), 'debit_amount': 'abc'},
              {'account_id': account_id('1111'), 'credit_amount': 100}], 'invalid amount'),
])
def test_invalid_entries_rejected_without_side_effects(client, login, lines, expected):
    response = client.post(URL, headers=login(), json=entry_payload(lines()))
    assert response.status_code == 400
    assert expected in response.get_json()['message']
    assert JournalEntry.query.count() == 0 and JournalEntryLine.query.count() == 0


def test_rejects_bad_type_date_currency_and_reserved_reference(client, login):
    headers = login()
    assert client.post(URL, headers=headers, json=entry_payload(balanced_lines(), entry_type='automated')).status_code == 400
    bad_date = entry_payload(balanced_lines())
    bad_date['entry_date'] = '24/12/2026'
    assert client.post(URL, headers=headers, json=bad_date).status_code == 400
    assert client.post(URL, headers=headers, json=entry_payload(balanced_lines(), currency_id=999)).status_code == 400
    eur = Currency.query.filter_by(code='EUR').first().id
    assert client.post(URL, headers=headers,
                       json=entry_payload(balanced_lines(), currency_id=eur, exchange_rate=0)).status_code == 400
    assert client.post(URL, headers=headers,
                       json=entry_payload(balanced_lines(), reference_number='REV:JE1')).status_code == 400
    assert JournalEntry.query.count() == 0


def test_entry_numbers_not_reused_after_delete(client, login, create_entry):
    headers = login()
    ids = [create_entry(headers=headers)['id'] for _ in range(3)]
    assert client.delete(f'{URL}/{ids[0]}', headers=headers).status_code == 200
    created = create_entry(headers=headers)
    numbers = [e.entry_number for e in JournalEntry.query.all()]
    assert len(numbers) == len(set(numbers)) == 3
    assert created['entry_number'].endswith('0004')


def test_create_audited_in_same_transaction(client, login, create_entry):
    created = create_entry()
    log = AuditLog.query.filter_by(table_name='journal_entries', record_id=created['id'], action='INSERT').one()
    assert log.user.username == 'admin'
    assert created['entry_number'] in log.new_values


# ---------------------------------------------------------------- read / update

def test_get_single_entry(client, login, create_entry):
    created = create_entry()
    response = client.get(f"{URL}/{created['id']}", headers=login())
    assert response.status_code == 200
    assert response.get_json()['entry_number'] == created['entry_number']
    assert client.get(f'{URL}/9999', headers=login()).status_code == 404


def test_update_draft_replaces_lines(client, login, create_entry):
    headers = login()
    created = create_entry(headers=headers)
    response = client.put(f"{URL}/{created['id']}", headers=headers,
                          json=entry_payload(balanced_lines(250, '5410', '4100'), description='edited'))
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body['description'] == 'edited' and body['total_debit'] == 250
    assert JournalEntryLine.query.count() == 2
    assert AuditLog.query.filter_by(record_id=created['id'], action='UPDATE').count() == 1


def test_update_rejects_posted_and_invalid(client, login, create_entry):
    headers = login()
    posted = create_entry(headers=headers, post=True)
    assert client.put(f"{URL}/{posted['id']}", headers=headers,
                      json=entry_payload(balanced_lines(5))).status_code == 400
    draft = create_entry(headers=headers)
    response = client.put(f"{URL}/{draft['id']}", headers=headers,
                          json=entry_payload([{'account_id': account_id('5410'), 'debit_amount': 1},
                                              {'account_id': account_id('1111'), 'credit_amount': 2}]))
    assert response.status_code == 400
    assert db.session.get(JournalEntry, draft['id']).total_debit == 100  # unchanged


# ---------------------------------------------------------------- post / reverse / unpost / delete

def test_post_rejects_unbalanced_stored_entry(client, login, create_entry):
    admin, manager = login(), login('manager')
    created = create_entry(headers=admin)
    assert client.post(f"{URL}/{created['id']}/submit", headers=admin).status_code == 200
    assert client.post(f"{URL}/{created['id']}/approve", headers=manager).status_code == 200
    line = JournalEntryLine.query.filter_by(journal_entry_id=created['id'], line_number=1).one()
    line.debit_amount = 999  # corrupted outside the API
    db.session.commit()
    response = client.post(f"{URL}/{created['id']}/post", headers=manager)
    assert response.status_code == 400 and 'not balanced' in response.get_json()['message']


def test_reverse_posted_entry(client, login, create_entry):
    headers = login()
    original = create_entry(headers=headers, post=True)
    response = client.post(f"{URL}/{original['id']}/reverse", headers=headers, json={'reason': 'duplicate'})
    assert response.status_code == 201, response.get_json()
    pending = response.get_json()
    # Phase 7: a second person posts the reversal (segregation of duties is on)
    assert pending['pending_review'] is True and pending['status'] == 'submitted'
    assert pending['is_posted'] is False
    tb = client.get('/api/v1/reports/trial-balance', headers=headers).get_json()
    assert tb['summary']['total_debit'] > 0  # nothing reversed yet
    own = client.post(f"{URL}/{pending['id']}/post", headers=headers)
    assert own.status_code == 403  # the requester cannot post their own reversal
    manager = login('manager')
    assert client.post(f"{URL}/{pending['id']}/approve", headers=manager).status_code == 200
    posted = client.post(f"{URL}/{pending['id']}/post", headers=manager)
    assert posted.status_code == 200, posted.get_json()
    reversal = posted.get_json()['entry']
    assert reversal['is_posted'] is True and reversal['is_reversal'] is True
    assert reversal['reference_number'] == f"REV:{original['entry_number']}"
    original_lines = {l['account_id']: l for l in original['lines']}
    for line in reversal['lines']:
        assert line['debit_amount'] == original_lines[line['account_id']]['credit_amount']
        assert line['credit_amount'] == original_lines[line['account_id']]['debit_amount']

    # The original is untouched and shows its reversal
    detail = client.get(f"{URL}/{original['id']}", headers=headers).get_json()
    assert detail['is_posted'] is True and detail['reversed_by']['id'] == reversal['id']

    # Net effect on the trial balance is zero
    tb = client.get('/api/v1/reports/trial-balance', headers=headers).get_json()
    assert tb['summary']['total_debit'] == 0 and tb['summary']['is_balanced'] is True


def test_reverse_rules(client, login, create_entry):
    headers = login()
    draft = create_entry(headers=headers)
    assert client.post(f"{URL}/{draft['id']}/reverse", headers=headers, json={'reason': 'x'}).status_code == 400
    posted = create_entry(headers=headers, post=True)
    assert client.post(f"{URL}/{posted['id']}/reverse", headers=headers, json={}).status_code == 400  # no reason
    early = (date.today() - timedelta(days=1)).isoformat()
    assert client.post(f"{URL}/{posted['id']}/reverse", headers=headers,
                       json={'reason': 'x', 'reversal_date': early}).status_code == 400
    reversal = client.post(f"{URL}/{posted['id']}/reverse", headers=headers, json={'reason': 'x'}).get_json()
    assert client.post(f"{URL}/{posted['id']}/reverse", headers=headers, json={'reason': 'x'}).status_code == 400
    assert client.post(f"{URL}/{reversal['id']}/reverse", headers=headers, json={'reason': 'x'}).status_code == 400


def test_unpost_disabled(client, login, create_entry):
    headers = login()
    posted = create_entry(headers=headers, post=True)
    assert client.post(f"{URL}/{posted['id']}/unpost", headers=headers).status_code == 410
    assert db.session.get(JournalEntry, posted['id']).is_posted is True


def test_delete_only_drafts(client, login, create_entry):
    headers = login()
    posted = create_entry(headers=headers, post=True)
    assert client.delete(f"{URL}/{posted['id']}", headers=headers).status_code == 400
    draft = create_entry(headers=headers)
    assert client.delete(f"{URL}/{draft['id']}", headers=headers).status_code == 200
    assert JournalEntryLine.query.filter_by(journal_entry_id=draft['id']).count() == 0
    assert AuditLog.query.filter_by(record_id=draft['id'], action='DELETE').count() == 1


# ---------------------------------------------------------------- permissions

def test_accountant_can_prepare_but_not_post(client, login, create_entry):
    accountant = login('accountant')
    created = create_entry(headers=accountant)
    assert client.post(f"{URL}/{created['id']}/submit", headers=accountant).status_code == 200
    assert client.post(f"{URL}/{created['id']}/post", headers=accountant).status_code == 403
    manager = login('manager')
    assert client.post(f"{URL}/{created['id']}/approve", headers=manager).status_code == 200
    assert client.post(f"{URL}/{created['id']}/post", headers=manager).status_code == 200


def test_auditor_is_read_only(client, login, create_entry):
    auditor = login('auditor')
    assert client.get(URL, headers=auditor).status_code == 200
    assert client.post(URL, headers=auditor, json=entry_payload(balanced_lines())).status_code == 403


def test_list_shows_reversal_links(client, login, create_entry):
    headers = login('admin')
    original = create_entry(post=True, headers=headers)
    reversal = client.post(f"/api/v1/journal-entries/{original['id']}/reverse", headers=headers,
                           json={'reason': 'mistake'}).get_json()
    entries = {e['id']: e for e in client.get('/api/v1/journal-entries', headers=headers).get_json()['entries']}
    assert entries[original['id']]['reversed_by']['id'] == reversal['id']
    assert entries[reversal['id']]['is_reversal'] and entries[reversal['id']]['reversed_by'] is None
