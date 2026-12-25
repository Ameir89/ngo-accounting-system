# README.md
# NGO Accounting System

A comprehensive financial management solution designed specifically for non-governmental organizations, charities, and non-profit entities.

## 🌟 Features

- **Multi-level Chart of Accounts** with hierarchical structure
- **Double-entry bookkeeping** with automated journal entries
- **Multi-currency support** with real-time exchange rates
- **Grant and funding management** with utilization tracking
- **Project-based accounting** with cost center allocation
- **Fixed asset management** with automated depreciation
- **Comprehensive reporting** and analytics
- **Multi-language support** (English/Arabic) with RTL
- **Role-based access control** and audit trails

## 🚀 Quick Start

### Using Docker (Recommended)

```bash
git clone <repository-url>
cd ngo-accounting-system
cp .env.production.example .env   # then replace every CHANGE_ME value
docker-compose up -d
docker-compose exec backend python database_setup.py create
```

### Manual Setup

```bash
# Backend
cd backend
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r ../requirements.txt
python database_setup.py create
python app.py

# Frontend
cd frontend
npm install
npm start
```

## 🌐 Access

- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:5000
- **Initial Login**: username `admin`. The password is taken from `ADMIN_PASSWORD` when running `database_setup.py`,
  or a random one is generated and printed once. Change it after the first login.

## 🔐 Configuration & upgrades

- Copy `.env.production.example` and replace every `CHANGE_ME`. In production the backend refuses to
  start without strong `SECRET_KEY` / `JWT_SECRET_KEY` values.
- Behind nginx set `TRUSTED_PROXY_COUNT=1`; set `FORCE_HTTPS=true` only once TLS is in place.
- `CORS_ORIGINS`: comma-separated list of allowed browser origins (not needed when nginx serves the
  frontend and proxies `/api` on the same origin).
- Frontend: set `REACT_APP_API_URL` (e.g. in `frontend/.env.local`) to the backend URL including `/api/v1`.

## 🗄️ Database schema (migrations)

The schema is managed by Alembic revisions in `backend/migrations` (Flask-Migrate); `db.create_all()` is
no longer used to change it.

```bash
cd backend
python database_setup.py upgrade     # apply pending migrations, then report any drift
python database_setup.py check       # compare the database with the models (exit 1 on drift)
python database_setup.py sync-roles  # upgrade + refresh the default role permissions
python database_setup.py cleanup     # delete expired sessions, lockouts and reset tokens
```

- **Upgrading an existing installation** (a database created before migrations existed): back it up, then
  run `python database_setup.py sync-roles`. It detects the missing migration history, creates only the
  new tables, stamps the baseline revision and applies later revisions; existing data is not modified.
  Default roles get the new permissions (`project_update`, `project_delete`, `budget_update`,
  `budget_delete`, `budget_approve`); custom roles are not changed.
- **Changing the schema**: edit `models.py`, then `flask --app app.py db revision --autogenerate -m "..."`,
  review the generated file (name constraints, PostgreSQL enums), and commit it. A test fails if the
  models and the migrations disagree.
- Budgets follow draft → submitted → approved. Only drafts can be edited or deleted, and whoever created or
  submitted a budget cannot approve it. Budgets that existed before the upgrade start as drafts.

## 📒 Accounting controls

Every journal entry, whether manual, a reversal, depreciation, revaluation, year-end closing or an import,
reaches the books through one service (`backend/services/posting_service.py`). It checks the balance in the
transaction currency and in the base currency, rejects inactive or header accounts, and enforces the
period rules below.

**Journal workflow (maker-checker).** Entries go draft → submitted → approved → posted. A rejected entry goes
back to draft with the reviewer's reason. Only drafts can be edited or deleted. Posted entries are never
changed; they are reversed. The person who prepared an entry cannot approve or post it. Entries whose
base-currency total reaches the approval threshold must be approved before they can be posted; smaller
entries can be posted once submitted. Defaults: threshold `0` (every entry needs approval) and segregation
of duties on. Both are set in the organization settings (`journal_approval_threshold`,
`enforce_segregation_of_duties`). Imported entries arrive as drafts and go through the same review.

**Fiscal years and periods.** `POST /api/v1/fiscal-years` creates a year with monthly periods. Each period
is open, closed (it can be reopened) or locked (final). Nothing can be posted into a closed or locked
period, and that includes reversals and automated entries. Once at least one fiscal year exists, every
posting date must fall inside one. Until then, every date is accepted, so existing installations keep
working.

**Year-end close.** `POST /fiscal-years/<id>/close` is refused while entries for the year are still
unposted. It posts a closing entry that zeroes revenue and expense and moves the surplus or deficit to the
closing account (`closing_account_code`, default `3100` Unrestricted Net Assets), then locks every period
of the year. `GET /fiscal-years/<id>/closing-preview` shows the entry before it is posted. The statement
of activities and budget actuals leave closing entries out, so a closed year still reports its own
results.

**Statements.** Accounts carry `is_contra`, `normal_balance`, `statement_classification` (current or
non-current asset or liability, restricted or unrestricted net assets), `functional_class` (program /
management and general / fundraising) and `is_postable`. Values are inherited from the parent account
when not set. The balance sheet shows signed balances: accumulated depreciation and an overdrawn bank
account reduce assets. Revenue less expense not yet closed appears as "Change in net assets", so the
statement balances. Reports are in the base currency of the organization settings.

**Multi-currency.** Every line stores `base_debit` and `base_credit`, its amount times the entry's exchange
rate. A foreign-currency entry without a rate takes the latest stored rate on or before its date. All
reports, budgets and dashboards use the base amounts. A rounding difference of up to 5 cents is placed on
the largest line, so the entry balances in both currencies. The base currency cannot change once entries
are posted. `POST /api/v1/currencies/revaluation` (with `dry_run` for a preview) revalues foreign-currency
asset and liability balances at a date. The difference goes to the FX gain or loss account
(`fx_gain_account_code` / `fx_loss_account_code`, defaults `4400` / `5600`).

**Donor dimensions.** Journal, invoice, voucher and purchase-order lines can carry a grant, a project
activity (`/projects/<id>/activities`) and a budget line.
- A grant tied to a project sets the line's project.
- An expense dated outside the grant period is refused.
- A budget line must belong to an approved budget and use the line's account.
- A grant's actual is the spending tagged with that grant. Untagged spending on its project still counts
  while the project has only one grant, so books kept before tagging still report.

**Accounts payable.** A supplier invoice is recorded as a draft with expense or asset lines. Approval by
another user (`supplier_invoice_approve`) posts Dr lines / Cr accounts payable (`ap_account_code`,
default `2110`). A payment requires a bank account in the invoice currency and posts Dr AP / Cr bank. If
the payment rate differs from the invoice rate, the difference is a realized FX gain or loss.
`GET /api/v1/suppliers/reconciliation/ap` compares the AP balance in the ledger with the open balances
of posted invoices. Invoices recorded before this upgrade have no journal entry; they are listed
separately, and their payments must be recorded as payment vouchers.

**Treasury** (`/api/v1/treasury`):
- Bank accounts are linked one-to-one to ledger accounts.
- Receipt and payment vouchers follow draft → approved by another user (posted), or cancelled.
- Bank statements are imported as a CSV file or as JSON. Matching is automatic (same amount, dates within
  5 days) or manual. The reconciliation report explains the difference between the statement and the
  ledger.
- Staff advances are issued on approval (Dr `1130` Staff Advances / Cr bank). They are settled with
  expense lines and refunds until nothing is left open.

**Budget control.** `GET /budgets/<id>/availability` shows, per line: budgeted, actual, committed (open
approved purchase orders not yet invoiced) and available. When an approved purchase order, invoice,
voucher, advance settlement or journal entry spends against a budget line, `budget_control_mode` decides
what happens: `off`, `warn` (the default; the response carries `budget_warnings`) or `block` (409).
Spending without a budget-line tag is not checked. An approved budget changes only through a revision
that another user approves, or a transfer between lines. Each one adds 1 to the budget's `version`, and
no line can drop below what is already spent or committed.

**Attachments** (`/api/v1/attachments`):
- Files are stored under `UPLOAD_FOLDER/attachments` (default `backend/uploads`) with a random name and a
  SHA-256. Put this folder on a persistent volume and include it in backups.
- Accepted types: pdf, images, office files, csv and txt, up to 10 MB (`MAX_ATTACHMENT_BYTES`).
- `attachment_required_types` (default `supplier_invoice,voucher`) and `attachment_required_threshold`
  (default `0`) decide which documents cannot be approved without an attachment.
- An attachment cannot be deleted once its document is posted.

**Upgrading to these controls** (migrations `0003` and `0004`): run `python database_setup.py sync-roles`.
- Existing posted entries become `posted`, and the rest become drafts.
- Base amounts are filled from each entry's exchange rate.
- Accounts named "Accumulated Depreciation" (or coded 1220) become contra assets.
- Accounts 4400 and 5600 are added if those codes are free.
- Account 1130 Staff Advances is added if the code is free (migration `0004`).
- New permissions: `journal_approve`, `period_read`, `period_manage`, `year_end_close`, `fx_revaluation`,
  `supplier_invoice_approve`, the treasury permissions (`bank_account_*`, `bank_reconcile`, `voucher_*`,
  `advance_*`) and `attachment_read` / `attachment_upload` / `attachment_delete`. The Financial Manager
  role gets all of them. Accountants can prepare vouchers and advances, and both accountants and clerks
  can attach documents.
- Supplier invoices created from now on start as drafts and need lines (or `expense_account_id`).
  Payments need `bank_account_id`, so create the bank accounts first.
- Unposted entries that were waiting to be posted must now be submitted and approved.

## 🤝 Grants, projects, procurement and governance

**Grants** (`/api/v1/grants/<id>/...`):
- *Tranches.* Each grant has planned instalments. Receiving one posts Dr bank / Cr grant revenue
  (`4100`). An `on_award` grant is first recognized in full (Dr `1121` Grants Receivable / Cr revenue),
  and its tranches then collect the receivable. Receipts can never exceed the grant amount.
- *Donor budget.* Categories (for example "Personnel" or "Travel") each have a budget in the grant
  currency, a flexibility % (default 10) and the expense accounts that count against them.
- *Eligibility rules*, for one grant or for all of a donor's grants: `not_allowed`, `max_amount` or
  `max_percent` on an account and its sub-accounts.
- *How the rules are enforced.* They are checked whenever an entry with grant-tagged expense lines is
  posted, whatever document posts it.
  - A rule breach is refused.
  - An account outside the donor budget is refused.
  - Spending over a category budget beyond its flexibility follows `budget_control_mode` (warning or
    refusal).
- *Restricted funds.* Grant revenue is restricted (`donor_restricted` on the account). Spending
  releases it: Dr `4910` / Cr `4920`, through `POST /grants/<id>/release`, or `/grants/release` for
  every open grant. At year end, restricted revenue closes to `3200` restricted net assets and
  everything else to `3100`.
- *Donor financial report.* `GET /grants/<id>/financial-report` (or `?format=csv`) shows budget vs
  actual per category, in grant currency and base currency, with a check that the report total equals
  the ledger.
- *Closeout* (`POST /grants/<id>/closeout`):
  - It refuses while entries tagged with the grant are unposted.
  - It releases what was spent and writes off an award that was never received.
  - It either refunds the unspent balance (Cr `2130` Refundable to Donors) or retains it (released to
    unrestricted).
  - It cancels the remaining planned tranches and closes the grant to postings.

**Projects** (`/api/v1/projects/<id>/...`):
- *Work plan.* Activities have dates, a planned budget, a person responsible, a status and a progress %.
  There are also milestones, a logframe (goal > outcome > output > activity) and indicators with
  baseline, target and dated measurements.
- *Reports.*
  - `progress`: per activity, spending (journal lines tagged with the activity) against its budget, its
    physical progress and the share of its schedule elapsed, with flags (over budget, behind schedule,
    spending ahead of progress).
  - `funding`: the share of each grant and of the organization's own funds.
  - `final-report`.
- *Closure.* A project closes only when every grant on it is closed out and nothing tagged with it is
  pending: no unposted entries, no open purchase orders, no open advances and no open requisitions.
  A closed project takes no postings until it is reopened, which needs a reason.

**Procurement** (`/api/v1/procurement`):
- *The cycle.* Requisition → approval (by someone other than the requester, with a budget check) → RFQ
  with quotations → comparison → award, which creates the purchase order → PO approval → goods receipt
  (GRN) → invoice.
- *Thresholds* set the method and the minimum number of quotations by estimated value. Organization
  rules and the rules of every donor funding the requisition apply, and the strictest wins.
- *Award.* It needs enough valid quotations. Choosing a quotation that is not the lowest needs a written
  justification. A direct purchase order without an RFQ is allowed only where one quotation is enough.
- *Three-way match.* Invoice lines may name the PO line they bill and the quantity. On approval, the
  quantity billed cannot exceed the quantity accepted on goods receipts, and the price cannot exceed the
  PO price by more than `match_tolerance_pct`. When `invoice_po_required_threshold` is set, invoices from
  that amount need a purchase order with linked lines.

**Governance** (`/api/v1/governance`):
- *Organizational units* (branches, offices, departments) form a tree. Users and projects belong to a
  unit.
- *Data scope.* A user with `data_scope = 'unit'` sees only the projects of their unit and the units
  below it, and the grants, budgets, requisitions, orders and journal entries tied to those projects
  (plus entries they prepared). Organization-wide statements and the dashboard return 403 for them.
  Existing users keep `all`.
- *Approval matrix.* Per document type (journal entry, supplier invoice, purchase order, requisition,
  voucher, advance, budget) and amount band, optionally per unit, a rule names the approving role or
  user. The most specific unit wins. Where a type has rules, an amount outside every band is refused.
  Types without rules work as before.
- *Delegation.* A user can delegate their approval authority to another user for dated periods and
  chosen document types. Approvals made under a delegation are audited with the person acted for. A
  delegate can never approve a document prepared by the person they act for.

**Upgrading** (migrations `0005` and `0006`): back up, upgrade, then run `python database_setup.py
sync-roles`.
- Accounts `2130`, `4900` (header), `4910` and `4920` are added if their codes are free.
- **Mark your restricted revenue accounts** (for example `4100` Grant Revenue) as `donor_restricted`. The
  upgrade does not change existing accounts, and releases need a restricted revenue account.
- New permissions:
  - Projects and grants: `project_close`, `mel_update`, `grant_receive`, `grant_closeout`.
  - Procurement: `requisition_read`, `requisition_create`, `requisition_approve`, `rfq_manage`,
    `goods_receipt_create`, `procurement_policy_manage`.
  - Governance: `org_unit_read`, `org_unit_manage`, `approval_rule_read`, `approval_rule_manage`,
    `delegation_manage`.
- New roles: Program Manager and Procurement Officer.
- No approval rules, thresholds or units exist after the upgrade, so behaviour is unchanged until you
  configure them.

## 🧪 Tests

```bash
cd backend
python -m pytest
```

CI (`.github/workflows/ci.yml`) runs the backend tests, the migrations on PostgreSQL 15
(`MIGRATION_TEST_DATABASE_URL`) and a frontend production build on every push and PR. The backend tests also
check that every request in `frontend/src/services/api.js` matches a backend route.

## 📚 Documentation

- [User Manual](docs/user-manual.md)
- [API Documentation](docs/api-documentation.yaml)
- [Deployment Guide](docs/deployment-guide.md)
- [Developer Guide](docs/developer-guide.md)

## 🤝 Contributing

Please read our [contributing guidelines](CONTRIBUTING.md) before submitting pull requests.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.