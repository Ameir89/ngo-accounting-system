#!/usr/bin/env python
# backend/scripts/benchmark_reports.py
"""Load test for the reports (G30): seed a ledger, then time every report.

    python scripts/benchmark_reports.py --database-url postgresql://user:pw@localhost:5432/bench --reset

Run it from backend/. It DROPS EVERY TABLE in the target database, so it
refuses anything but a local database unless --allow-remote is given. Never
point it at a database with real data.

What it does:
1. Builds the schema with the Alembic migrations (so the real indexes are used).
2. Seeds the default chart of accounts, 10 cost centers, 40 projects,
   10 donors, 40 grants, a budget, and --lines posted journal lines spread
   over two years (bulk inserts), then ANALYZE.
3. Calls every report and dashboard endpoint through the Flask app (the same
   code path as production, without the network), --runs times each after a
   warm-up, and prints the median / p95 / max time and the number of SQL
   statements per request (a high or growing count means an N+1 pattern).

Results for the project's reference run are in docs/performance.md.
"""
import argparse
import json
import os
import random
import statistics
import sys
import time
from datetime import date, timedelta
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')  # app.py builds a module-level app

from sqlalchemy import event, insert, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from utils.clock import utcnow  # noqa: E402

PASSWORD = 'Bench!Passw0rd-2026'
YEAR = 2026


def endpoints(budget_id):
    start, end = f'{YEAR}-01-01', f'{YEAR}-12-31'
    return [
        ('Trial balance', f'/api/v1/reports/trial-balance?as_of_date={end}'),
        ('Balance sheet', f'/api/v1/reports/balance-sheet?as_of_date={end}'),
        ('Balance sheet (comparative)', f'/api/v1/reports/balance-sheet?as_of_date={end}&comparative=true'),
        ('Income statement', f'/api/v1/reports/income-statement?start_date={start}&end_date={end}'),
        ('Income statement (comparative)',
         f'/api/v1/reports/income-statement?start_date={start}&end_date={end}&comparative=true'),
        ('Cash flow', f'/api/v1/reports/cash-flow?start_date={start}&end_date={end}'),
        ('Grant utilization', '/api/v1/reports/grant-utilization'),
        ('Project financial summary', f'/api/v1/reports/project-financial-summary?start_date={start}&end_date={end}'),
        ('Aging (payables)', f'/api/v1/reports/aging-analysis?report_type=payables&as_of_date={end}'),
        ('Aging (receivables)', f'/api/v1/reports/aging-analysis?report_type=receivables&as_of_date={end}'),
        ('Budget comparison', f'/api/v1/reports/budget-comparison?budget_id={budget_id}'),
        ('Dashboard overview', '/api/v1/dashboard/overview'),
        ('Dashboard financial summary', '/api/v1/dashboard/financial-summary'),
        ('Dashboard revenue trend', '/api/v1/dashboard/charts/revenue-trend'),
        ('Dashboard expense breakdown', '/api/v1/dashboard/charts/expense-breakdown'),
        ('Journal entries (page 1)', '/api/v1/journal-entries?page=1&per_page=50'),
        ('Chart of accounts', '/api/v1/accounts'),
    ]


def build_app(database_url):
    from app import create_app
    return create_app('testing', {
        'SQLALCHEMY_DATABASE_URI': database_url,
        'RATELIMIT_ENABLED': False,
        'AUTH_TOKENS_IN_BODY': True,
        'SQLALCHEMY_ENGINE_OPTIONS': {'pool_pre_ping': True},
    })


def reset_and_migrate(db):
    from flask_migrate import upgrade
    import database_setup
    db.session.remove()
    db.drop_all()
    with db.engine.begin() as connection:
        connection.execute(text('DROP TABLE IF EXISTS alembic_version'))
    upgrade(directory=database_setup.MIGRATIONS_DIR)


def seed(db, line_count, seed_value=2026):
    import database_setup
    from werkzeug.security import generate_password_hash
    from models import (Account, Budget, BudgetLine, CostCenter, Currency, Donor, Grant, GrantStatus,
                        JournalEntry, JournalEntryLine, Project, Role, User, AccountType)
    rng = random.Random(seed_value)

    database_setup.create_default_currencies()
    database_setup.create_default_roles()
    database_setup.create_chart_of_accounts()
    database_setup.create_organization_settings()
    admin_role = Role.query.filter_by(name='Administrator').one()
    admin = User(username='bench', email='bench@example.invalid', password=generate_password_hash(PASSWORD),
                 first_name='Bench', last_name='Admin', role_id=admin_role.id)
    db.session.add(admin)
    db.session.flush()

    currency = Currency.query.filter_by(is_base_currency=True).first()
    cost_centers = [CostCenter(code=f'BC{i:02d}', name=f'Bench center {i}') for i in range(10)]
    db.session.add_all(cost_centers)
    db.session.flush()
    projects = [Project(code=f'BP{i:03d}', name=f'Bench project {i}', cost_center_id=cost_centers[i % 10].id)
                for i in range(40)]
    donors = [Donor(name=f'Bench donor {i}') for i in range(10)]
    db.session.add_all(projects + donors)
    db.session.flush()
    grants = [Grant(grant_number=f'BG{i:03d}', title=f'Bench grant {i}', donor_id=donors[i % 10].id,
                    project_id=projects[i].id, amount=Decimal('500000'), currency_id=currency.id,
                    start_date=date(YEAR - 1, 1, 1), end_date=date(YEAR + 1, 12, 31), status=GrantStatus.ACTIVE)
              for i in range(40)]
    db.session.add_all(grants)
    db.session.flush()

    postable = Account.query.filter(Account.is_active.is_(True), Account.is_postable.is_(True)).all()
    expenses = [a for a in postable if a.account_type == AccountType.EXPENSE]
    revenues = [a for a in postable if a.account_type == AccountType.REVENUE and not a.code.startswith('49')]
    cash = [a for a in postable if a.account_type == AccountType.ASSET and a.code.startswith('11')][:3]
    if not (expenses and revenues and cash):
        raise SystemExit('The default chart of accounts is missing expense, revenue or cash accounts')

    budget = Budget(name='Bench budget', budget_year=YEAR, start_date=date(YEAR, 1, 1), end_date=date(YEAR, 12, 31),
                    status='approved', is_active=True, created_by=admin.id)
    db.session.add(budget)
    db.session.flush()
    db.session.add_all([BudgetLine(budget_id=budget.id, account_id=a.id, budgeted_amount=Decimal('100000'),
                                   cost_center_id=cost_centers[n % 10].id) for n, a in enumerate(expenses)])
    db.session.commit()

    entry_table, line_table = JournalEntry.__table__, JournalEntryLine.__table__
    start_day = date(YEAR - 1, 1, 1)
    days = (date(YEAR, 12, 31) - start_day).days
    entry_id = (db.session.execute(text('SELECT COALESCE(MAX(id), 0) FROM journal_entries')).scalar() or 0)
    line_id = (db.session.execute(text('SELECT COALESCE(MAX(id), 0) FROM journal_entry_lines')).scalar() or 0)
    entries, lines, written = [], [], 0
    started = time.perf_counter()
    while written < line_count:
        entry_id += 1
        entry_date = start_day + timedelta(days=rng.randrange(days + 1))
        project = rng.choice(projects)
        amount = Decimal(rng.randrange(1000, 500000)) / 100
        expense = rng.random() < 0.7
        debit, credit = ((rng.choice(expenses), rng.choice(cash)) if expense
                         else (rng.choice(cash), rng.choice(revenues)))
        entries.append({
            'id': entry_id, 'entry_number': f'BE{entry_id:09d}', 'entry_date': entry_date,
            'description': f'Bench entry {entry_id}', 'entry_type': 'MANUAL',
            'reference_number': f'REF{entry_id % 5000}', 'total_debit': amount, 'total_credit': amount,
            'currency_id': currency.id, 'exchange_rate': 1, 'is_posted': True, 'created_by': admin.id,
            'created_at': utcnow(), 'posted_at': utcnow(), 'posted_by': admin.id,
            'status': 'posted', 'source': 'manual',
        })
        for number, (account, dr, cr) in enumerate(((debit, amount, 0), (credit, 0, amount)), start=1):
            line_id += 1
            lines.append({
                'id': line_id, 'journal_entry_id': entry_id, 'account_id': account.id,
                'cost_center_id': project.cost_center_id, 'project_id': project.id,
                'description': None, 'debit_amount': dr, 'credit_amount': cr,
                'base_debit': dr, 'base_credit': cr, 'line_number': number,
                'grant_id': grants[projects.index(project)].id if expense else None,
            })
        written += 2
        if len(lines) >= 10000:
            db.session.execute(insert(entry_table), entries)
            db.session.execute(insert(line_table), lines)
            db.session.commit()
            entries, lines = [], []
            print(f'  {written:,} lines...', flush=True)
    if lines:
        db.session.execute(insert(entry_table), entries)
        db.session.execute(insert(line_table), lines)
        db.session.commit()

    if db.engine.dialect.name == 'postgresql':
        with db.engine.begin() as connection:
            for table in ('journal_entries', 'journal_entry_lines'):
                connection.execute(text(
                    f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT MAX(id) FROM {table}))"))
        with db.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
            connection.execute(text('ANALYZE'))
    print(f'Seeded {written:,} lines ({entry_id:,} entries) in {time.perf_counter() - started:.1f}s')
    return budget.id


def measure(app, db, budget_id, runs):
    client = app.test_client()
    response = client.post('/api/v1/auth/login', json={'username': 'bench', 'password': PASSWORD})
    if response.status_code != 200:
        raise SystemExit(f'Login failed: {response.get_json()}')
    headers = {'Authorization': f"Bearer {response.get_json()['access_token']}"}

    counter = {'n': 0}

    @event.listens_for(db.engine, 'before_cursor_execute')
    def _count(*_args, **_kwargs):
        counter['n'] += 1

    results = []
    for label, url in endpoints(budget_id):
        client.get(url, headers=headers)  # warm-up
        timings, statuses, queries = [], set(), 0
        for _ in range(runs):
            counter['n'] = 0
            started = time.perf_counter()
            reply = client.get(url, headers=headers)
            timings.append((time.perf_counter() - started) * 1000)
            statuses.add(reply.status_code)
            queries = counter['n']
        timings.sort()
        p95 = timings[min(len(timings) - 1, max(0, round(0.95 * len(timings)) - 1))]
        results.append({'report': label, 'url': url, 'status': sorted(statuses),
                        'median_ms': round(statistics.median(timings), 1), 'p95_ms': round(p95, 1),
                        'max_ms': round(timings[-1], 1), 'queries': queries})
        print(f"  {label:<34} median {results[-1]['median_ms']:>8.1f} ms   p95 {p95:>8.1f} ms   "
              f"queries {queries:>4}   status {sorted(statuses)}", flush=True)
    event.remove(db.engine, 'before_cursor_execute', _count)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database-url', required=True)
    parser.add_argument('--lines', type=int, default=100_000)
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--reset', action='store_true', help='drop every table first (required)')
    parser.add_argument('--allow-remote', action='store_true')
    parser.add_argument('--output', help='write the results as JSON to this file')
    args = parser.parse_args(argv)

    url = make_url(args.database_url)
    if not args.reset:
        parser.error('--reset is required: the benchmark drops every table in the target database')
    if url.host not in (None, 'localhost', '127.0.0.1', '::1') and not args.allow_remote:
        parser.error(f'refusing to wipe a non-local database ({url.host}); pass --allow-remote if you are sure')

    from models import db
    app = build_app(args.database_url)
    with app.app_context():
        print(f'Database: {url.render_as_string(hide_password=True)}')
        reset_and_migrate(db)
        budget_id = seed(db, args.lines)
        print(f'Timing {args.runs} runs per report (after one warm-up):')
        results = measure(app, db, budget_id, args.runs)
        slow = [r for r in results if r['p95_ms'] >= 1000]
        summary = {'database': db.engine.dialect.name,
                   'server_version': '.'.join(map(str, db.engine.dialect.server_version_info or ())),
                   'lines': args.lines, 'runs': args.runs, 'results': results,
                   'all_under_1s': not slow}
        if args.output:
            with open(args.output, 'w', encoding='utf-8') as handle:
                json.dump(summary, handle, indent=2)
        print('All reports under 1 s (p95).' if not slow else
              'Over 1 s (p95): ' + ', '.join(r['report'] for r in slow))
        return 0 if not slow else 1


if __name__ == '__main__':
    sys.exit(main())
