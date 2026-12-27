# backend/api/reports/blueprint.py
"""The reports blueprint and request validator shared by the report modules."""
from flask import Blueprint

from utils.request_validator import RequestValidator

reports_bp = Blueprint('reports', __name__)
validator = RequestValidator()
