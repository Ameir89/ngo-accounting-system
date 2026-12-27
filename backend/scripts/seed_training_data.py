#!/usr/bin/env python
# backend/scripts/seed_training_data.py
"""Training environment (Phase 6): a small, realistic NGO dataset for the
exercises in docs/training-plan.md.

    python scripts/seed_training_data.py --database-url postgresql://user:pw@localhost/ngo_training --reset

NEVER point it at production. It refuses unless the database is local (use
--allow-remote for a dedicated training server), refuses when FLASK_ENV is
production, and with --reset DROPS EVERY TABLE in the target database first.

What it creates:
* the default currencies, roles, chart of accounts and settings;
* one training user per role (train.admin, train.finance, train.accountant,
  train.program, train.procurement, train.clerk, train.auditor) sharing one
  generated password, printed once at the end;
* 3 cost centers, 3 projects, 2 donors, 2 active grants and 3 suppliers;
* through the API and the maker-checker workflow (accountant prepares,
  financial manager approves and posts): a posted opening balance and a posted
  donation; one draft entry and one entry waiting for approval, which the
  approval exercises use.
"""
import argparse
import os
import secrets
import string
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')  # app.py builds a module-level app

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

TRAINING_USERS = [
    ('train.admin', 'Administrator', 'Training', 'Administrator'),
    ('train.finance', 'Financial Manager', 'Training', 'Finance Manager'),
    ('train.accountant', 'Accountant', 'Training', 'Accountant'),
    ('train.program', 'Program Manager', 'Training', 'Program Manager'),
    ('train.procurement', 'Procurement Officer', 'Training', 'Procurement'),
    ('train.clerk', 'Data Entry Clerk', 'Training', 'Clerk'),
    ('train.auditor', 'Auditor', 'Training', 'Auditor'),
]


def generate_password():
    alphabet = string.ascii_letters + string.digits
    core = ''.join(secrets.choice(alphabet) for _ in range(14))
    return f'Tr{core}!7a'  # upper, lower, digit and symbol for the password policy


def check_target(database_url, allow_remote):
    if os.environ.get('FLASK_ENV') == 'production':
        raise SystemExit('FLASK_ENV is production: the training data is never loaded there')
    url = make_url(database_url)
    if url.drivername.startswith('postgresql') and url.host not in (None, '', 'localhost', '127.0.0.1') \
            and not allow_remote:
        raise SystemExit(f'{url.host} is not local: pass --allow-remote for a dedicated training server')


def build_app(database_url):
    from app import create_app
    return create_app('testing', {
        'SQLALCHEMY_DATABASE_URI': database_url,
        'RATELIMIT_ENABLED': False,
        'AUTH_TOKENS_IN_BODY': True,
        'CELERY_TASK_ALWAYS_EAGER': True,
    })


def reset_and_migrate(db):
    from flask_migrate import upgrade
    import database_setup
    db.session.remove()
    db.drop_all()
    with db.engine.begin() as connection:
        connection.execute(text('DROP TABLE IF EXISTS alembic_version'))
    upgrade(directory=database_setup.MIGRATIONS_DIR)


def seed_master_data(db, password):
    import database_setup
    from werkzeug.security import generate_password_hash
    from models import CostCenter, Currency, Donor, Grant, GrantStatus, Project, Role, Supplier, User

    database_setup.create_default_currencies()
    database_setup.create_default_roles()
    database_setup.create_chart_of_accounts()
    database_setup.create_organization_settings()

    for username, role_name, first, last in TRAINING_USERS:
        role = Role.query.filter_by(name=role_name).one()
        db.session.add(User(username=username, email=f'{username}@training.invalid',
                            password=generate_password_hash(password), first_name=first, last_name=last,
                            role_id=role.id, is_active=True))
    base = Currency.query.filter_by(is_base_currency=True).first()
    centers = [CostCenter(code=code, name=name) for code, name in
               (('EDU', 'Education programme'), ('HLT', 'Health programme'), ('ADM', 'Administration'))]
    db.session.add_all(centers)
    db.session.flush()
    projects = [Project(code=code, name=name, cost_center_id=center.id) for (code, name), center in zip(
        (('EDU-P001', 'School rehabilitation'), ('HLT-P001', 'Mobile clinics'), ('ADM-P001', 'Core costs')),
        centers)]
    donors = [Donor(name='Training Foundation'), Donor(name='Community Fund')]
    db.session.add_all(projects + donors)
    db.session.flush()
    year = date.today().year
    db.session.add_all([
        Grant(grant_number='TG-001', title='School rehabilitation grant', donor_id=donors[0].id,
              project_id=projects[0].id, amount=120000, currency_id=base.id, start_date=date(year, 1, 1),
              end_date=date(year + 1, 6, 30), status=GrantStatus.ACTIVE),
        Grant(grant_number='TG-002', title='Mobile clinics grant', donor_id=donors[1].id,
              project_id=projects[1].id, amount=80000, currency_id=base.id, start_date=date(year, 1, 1),
              end_date=date(year, 12, 31), status=GrantStatus.ACTIVE),
    ])
    db.session.add_all([Supplier(supplier_number=f'SUP-{n:03d}', name=name, payment_terms='30 days')
                        for n, name in enumerate(('Office Mart', 'BuildCo Contractors', 'MedSupply Ltd'), 1)])
    db.session.commit()


def seed_entries(client, password):
    from models import Account

    def account(code):
        return Account.query.filter_by(code=code).one().id

    def login(username):
        response = client.post('/api/v1/auth/login', json={'username': username, 'password': password})
        if response.status_code != 200:
            raise SystemExit(f'Login as {username} failed: {response.get_json()}')
        return {'Authorization': f"Bearer {response.get_json()['access_token']}"}

    def entry(headers, description, entry_date, lines):
        response = client.post('/api/v1/journal-entries', headers=headers, json={
            'entry_date': entry_date.isoformat(), 'description': description,
            'lines': [{'account_id': account(code), 'debit_amount': dr, 'credit_amount': cr}
                      for code, dr, cr in lines]})
        if response.status_code != 201:
            raise SystemExit(f'Creating "{description}" failed: {response.get_json()}')
        return response.get_json()

    def step(headers, entry_id, action):
        response = client.post(f'/api/v1/journal-entries/{entry_id}/{action}', headers=headers)
        if response.status_code != 200:
            raise SystemExit(f'{action} of entry {entry_id} failed: {response.get_json()}')

    accountant, finance = login('train.accountant'), login('train.finance')
    first_of_month = date.today().replace(day=1)
    posted = [
        ('Opening balances (training)', first_of_month,
         [('1111', 250000, 0), ('1112', 100000, 0), ('3100', 0, 250000), ('3200', 0, 100000)]),
        ('Donation received - Community Fund', first_of_month + timedelta(days=1),
         [('1111', 5000, 0), ('4200', 0, 5000)]),
    ]
    for description, entry_date, lines in posted:
        created = entry(accountant, description, entry_date, lines)
        step(accountant, created['id'], 'submit')
        step(finance, created['id'], 'approve')
        step(finance, created['id'], 'post')
    entry(accountant, 'Office supplies - Office Mart (draft for exercise 3)', date.today(),
          [('5410', 450, 0), ('1111', 0, 450)])
    waiting = entry(accountant, 'Utilities - waiting for approval (exercise 4)', date.today(),
                    [('5420', 1200, 0), ('1111', 0, 1200)])
    step(accountant, waiting['id'], 'submit')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database-url', required=True)
    parser.add_argument('--reset', action='store_true', help='drop every table first')
    parser.add_argument('--allow-remote', action='store_true')
    args = parser.parse_args(argv)
    check_target(args.database_url, args.allow_remote)

    app = build_app(args.database_url)
    from models import JournalEntry, db
    with app.app_context():
        if args.reset:
            reset_and_migrate(db)
        else:
            import database_setup
            database_setup.migrate_database()
            if JournalEntry.query.first() is not None:
                raise SystemExit('The database already has journal entries: use --reset on a training database')
        password = generate_password()
        seed_master_data(db, password)
        seed_entries(app.test_client(), password)
        print('Training data loaded.')
        print('Users: ' + ', '.join(username for username, *_ in TRAINING_USERS))
        print(f'Shared training password (shown once): {password}')


if __name__ == '__main__':
    main()
