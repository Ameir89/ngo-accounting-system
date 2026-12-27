# backend/api/suppliers/blueprint.py
"""The suppliers blueprint and request validator shared by the suppliers modules."""
from flask import Blueprint

from utils.request_validator import RequestValidator

suppliers_bp = Blueprint('suppliers', __name__)
validator = RequestValidator()
