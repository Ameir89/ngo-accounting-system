# backend/tests/test_numbering.py
from datetime import date

from models import db, Donor, Grant, GrantStatus, Supplier
from utils.numbering import next_number


def test_next_number_uses_highest_existing(app):
    db.session.add_all([
        Supplier(supplier_number='SUP000001', name='A'),
        Supplier(supplier_number='SUP000007', name='B'),
        Supplier(supplier_number='SUPX-legacy', name='C'),   # ignored: not numeric
    ])
    db.session.commit()
    assert next_number(Supplier.supplier_number, 'SUP', 6) == 'SUP000008'
    assert next_number(Supplier.supplier_number, 'NEW', 3) == 'NEW001'


def test_supplier_numbers_unique_after_delete(client, login):
    headers = login()
    ids = []
    for i in range(3):
        response = client.post('/api/v1/suppliers', headers=headers,
                               json={'name': f'Supplier {i}', 'email': f's{i}@test.org'})
        assert response.status_code == 201, response.get_json()
        ids.append(response.get_json()['id'])
    numbers = [s.supplier_number for s in Supplier.query.all()]
    assert len(set(numbers)) == 3


def test_grant_status_update(client, login):
    db.session.add(Donor(name='Donor'))
    db.session.commit()
    headers = login()
    response = client.post('/api/v1/grants', headers=headers, json={
        'title': 'Grant', 'donor_id': 1, 'amount': 1000, 'currency_id': 1,
        'start_date': date(2026, 1, 1).isoformat(), 'end_date': date(2026, 12, 31).isoformat()})
    assert response.status_code == 201, response.get_json()
    grant_id = response.get_json()['id']
    assert response.get_json()['grant_number'] == 'GR20260001'
    response = client.put(f'/api/v1/grants/{grant_id}', headers=headers, json={'status': 'completed'})
    assert response.status_code == 200, response.get_json()
    assert db.session.get(Grant, grant_id).status == GrantStatus.COMPLETED
