# backend/api/suppliers/__init__.py
"""Suppliers and accounts payable API (/api/v1/suppliers), split by area (Phase 9).

    blueprint.py        suppliers_bp and the shared request validator
    directory.py        suppliers
    purchase_orders.py  purchase orders
    invoices.py         supplier invoices, approval, AP reconciliation
    payments.py         payments
    analytics.py        analytics summary

Importing the package registers every route; URLs and endpoint names are
those of the former single module (tests/test_api_packages.py).
"""
from .blueprint import suppliers_bp
from . import analytics, directory, invoices, payments, purchase_orders  # noqa: F401  (registers the routes)

__all__ = ['suppliers_bp']
