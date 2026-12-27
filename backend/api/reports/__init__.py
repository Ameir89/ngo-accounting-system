# backend/api/reports/__init__.py
"""Financial reports API (/api/v1/reports), split by report family (Phase 8).

    blueprint.py       reports_bp and the shared request validator
    financial_data.py  pure builders: trial balance, balance sheet, income statement
    statements.py      routes of the core statements and the cash flow
    programme.py       grant utilization, project financial summary
    aging.py           accounts payable aging
    budget.py          budget against actuals

Importing the package registers every route on reports_bp; the URLs and
endpoint names are those of the former single module.
"""
from .blueprint import reports_bp
from . import aging, budget, programme, statements  # noqa: F401  (registers the routes)
from .financial_data import build_balance_sheet, build_income_statement, build_trial_balance

__all__ = ['reports_bp', 'build_trial_balance', 'build_balance_sheet', 'build_income_statement']
