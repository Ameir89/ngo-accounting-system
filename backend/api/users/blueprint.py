# backend/api/users/blueprint.py
"""The users blueprint and request validator shared by the users modules."""
from flask import Blueprint

from utils.request_validator import RequestValidator

users_bp = Blueprint('users', __name__)
validator = RequestValidator()
