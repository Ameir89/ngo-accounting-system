# Report performance (G30)

Acceptance target: every report answers in **under 1 second at 100,000 ledger lines**.

## How it was measured

```bash
cd backend
# an empty, local, throw-away PostgreSQL database: the script drops every table in it
python scripts/benchmark_reports.py --database-url postgresql://postgres:pw@localhost:5432/bench --reset     --lines 100000 --runs 10 --output bench.json
```

The script:

1. Builds the schema with the Alembic migrations, so the real indexes are used.
2. Seeds the default chart of accounts, 10 cost centers, 40 projects with 40 grants, a budget, and
   **100,000 posted journal lines** (50,000 entries over two years, 70% expenses and 30% revenue,
   tagged with projects and grants).
3. Calls each endpoint through the Flask app: one warm-up, then 10 timed runs. It also counts the SQL
   statements per request.

The timings cover the API code and the SQL, not the network or nginx.

**Reference run:** PostgreSQL 16.14 in Docker on a developer laptop (Windows 11),
Python 3, a single process. The figures are milliseconds, median / p95. A "before" run was taken on the
Phase 4 code with the 0008 indexes already in place, so the difference between the columns comes from
the query changes. The "after" run overlapped with the backend test suite on the same machine, so its
figures are on the pessimistic side.

| Endpoint | Before: ms (median / p95) | Before: queries | After: ms (median / p95) | After: queries |
|---|---|---|---|---|
| Trial balance | 70 / 98 | 6 | 81 / 137 | 4 |
| Balance sheet | 95 / 106 | 10 | 100 / 213 | 8 |
| Balance sheet (comparative) | 148 / 153 | 15 | 139 / 147 | 13 |
| Income statement | 72 / 80 | 13 | 69 / 99 | 11 |
| Income statement (comparative) | 151 / 168 | 21 | 131 / 148 | 19 |
| Cash flow | 422 / 525 | 9 | 389 / 613 | 7 |
| Grant utilization | 514 / 600 | 134 | 147 / 162 | 9 |
| Project financial summary | 405 / 426 | 94 | 66 / 148 | 7 |
| Aging (payables) | 8 / 9 | 4 | 7 / 8 | 4 |
| Aging (receivables) | 15 / 19 | 7 | 13 / 14 | 7 |
| Budget comparison | 87 / 98 | 27 | 78 / 94 | 18 |
| Dashboard overview | 15653 / 16517 | 127 | 486 / 708 | 29 |
| Dashboard financial summary | 131 / 156 | 6 | 133 / 178 | 6 |
| Dashboard revenue trend | 52 / 82 | 4 | 48 / 61 | 4 |
| Dashboard expense breakdown | 51 / 55 | 4 | 49 / 59 | 4 |
| Journal entries (page 1) | 194 / 204 | 117 | 44 / 54 | 13 |
| Chart of accounts | 18 / 21 | 9 | 15 / 18 | 9 |

**Result: all endpoints are under 1 s at p95.** The slowest is the dashboard overview, at about 0.5 s
median.

## What changed

- **Indexes (migration 0008).**
  - Every foreign key column is indexed (`models._index_foreign_keys`); PostgreSQL does not do this by
    itself.
  - Query-shaped indexes: `journal_entries(entry_date, is_posted)`, `status`, `source` and
    `reference_number`; `journal_entry_lines(account_id, journal_entry_id)` for the trial balance and
    account totals; and `audit_logs(table_name, record_id)` and `timestamp`.
- **Dashboard overview: 15.6 s → about 0.5 s, and correct figures.**
  - The monthly revenue query joined the lines to every account (a cartesian product). Each month's
    revenue was multiplied by the number of accounts and the query scanned lines × accounts rows.
  - Cash balances now come from one grouped query instead of one query per account.
  - The 12-month cash trend comes from 2 queries instead of 12 cumulative scans. Its months are now
    true calendar months; the old code stepped back 30 days at a time, which could repeat or skip a
    month.
- **Grant utilization (report and dashboard).** `actuals_service.grant_actuals()` computes every grant
  in 3 queries instead of 2 per grant, with the same definition as `grant_actual()`. A test checks that
  both give the same numbers.
- **Project financial summary.** One grouped query for the actuals and one for the grant funding,
  instead of two queries per project.
- **Journal entry list.** Lines, accounts, cost centers, projects, currency and users are eager-loaded.
  The organization settings are read once per request instead of once per entry. The list now runs 13
  queries for 50 entries, down from 117.
- **Budget comparison.** The budget lines' accounts and cost centers are preloaded.

`tests/test_performance.py` checks that these endpoints run the same number of queries for 2 entries and
for 10 (and for 1 grant and for 6), so an N+1 query that comes back fails the tests.

## Notes for production

- **Size.** 100,000 lines is about 10 years of a medium NGO's books.
  - The trial balance, balance sheet and income statement are single aggregate queries; they grow
    linearly and stay well inside the budget.
  - The dashboard overview is cached organization-wide for `DASHBOARD_CACHE_SECONDS` (default 60,
    `0` turns it off), see the load test below.
- **Monitoring.** `/metrics` exposes `ngo_http_request_duration_seconds` per route. Alert on its p95
  above 1 s to see a slowdown before users report it.
- **Migration time.** On a large existing database, migration 0008 builds the indexes with plain
  `CREATE INDEX`, which blocks writes to each table while it builds. Run it in a quiet window.

## Concurrent load test (Phase 6)

`scripts/load_test.py` simulates people using the system at the same time. Each virtual user
requests a weighted mix of the dashboard, journal list, chart of accounts and four reports, with
0.5–1.5 s of think time between requests. It fails if any endpoint's p95 goes above 2 s or if more
than 1 % of requests fail.

Reference run on 2026-12-25: 50 virtual users for 60 s, after a 10 s ramp-up. Same 100,000-line
PostgreSQL 16 ledger as above, served by **one** Python process (the threaded development server on
a Windows workstation). Production runs several gunicorn workers, so this is a worst case for one
worker.

| Endpoint | Requests | p50 (ms) | p95 (ms) | Max (ms) |
|---|---|---|---|---|
| Dashboard overview | 712 | 69 | 335 | 2836 |
| Journal entries | 703 | 176 | 491 | 678 |
| Chart of accounts | 321 | 352 | 903 | 1199 |
| Trial balance | 350 | 196 | 541 | 801 |
| Income statement | 178 | 212 | 633 | 834 |
| Balance sheet | 168 | 226 | 588 | 904 |
| Grant utilization | 195 | 239 | 514 | 841 |

Totals: 2,627 requests, 36.8 requests/s, 0 errors. **Passed.**

The first run, without the dashboard cache, failed. The dashboard overview (about 30 queries, about
0.5 s alone) had a p95 of 4.3 s, and it held up the other requests: 20 requests/s in total. With the
60 s organization-wide cache, its p95 fell to 0.33 s and the throughput nearly doubled. The cache is
safe to share because the overview needs an organization-wide data scope. Each worker refreshes its
copy at least once a minute.

Before go-live, repeat the test on a staging server built like production (compose file, gunicorn
workers, a copy of the real data):

```bash
LOAD_TEST_PASSWORD=... python scripts/load_test.py --base-url https://staging.example.org     --username loadtest --users 50 --duration 300 --output load-staging.json
```

* Use a read-only user without two-factor authentication, for example the Auditor role.
* A user holds at most 3 sessions, so by default the virtual users share one session. To sign
  each one in separately, create `loadtest1`..`loadtestN` and pass `--username 'loadtest{n}'`.

