# backend/utils/schemas.py
"""Request schemas (marshmallow) and the @use_schema decorator.

    @bp.route('', methods=['POST'])
    @check_permission('asset_create')
    @use_schema(AssetCreateSchema)
    def create_asset():
        data = request.validated_data   # typed, unknown keys rejected

A body that does not match answers 400 {"message": "Validation failed",
"errors": {field: [messages]}} through the app-wide ValidationError handler
(utils/error_handlers.py), before the endpoint runs.
"""
from functools import wraps

from flask import request
from marshmallow import EXCLUDE, RAISE, Schema, ValidationError, fields, validate, validates_schema

TOTP_CODE = validate.Regexp(r'^\s*\d{3}\s?\d{3}\s*$', error='Enter the 6-digit code')
PERIOD = validate.Regexp(r'^\d{4}-(0[1-9]|1[0-2])$', error='Use YYYY-MM')


def use_schema(schema_class, partial=False):
    """Validate the JSON body with schema_class; the result is request.validated_data."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            payload = request.get_json(silent=True)
            if payload is None:
                payload = {}
            if not isinstance(payload, dict):
                raise ValidationError({'_schema': ['The body must be a JSON object']})
            request.validated_data = schema_class().load(payload, partial=partial)
            return func(*args, **kwargs)
        return wrapper
    return decorator


class _Strict(Schema):
    class Meta:
        unknown = RAISE


# --------------------------------------------------------------------------- auth / 2FA
class TwoFactorLoginSchema(_Strict):
    mfa_token = fields.Str(required=True, validate=validate.Length(min=10, max=500))
    code = fields.Str(validate=TOTP_CODE)
    recovery_code = fields.Str(validate=validate.Length(min=8, max=20))

    @validates_schema
    def one_factor(self, data, **_kwargs):
        if not data.get('code') and not data.get('recovery_code'):
            raise ValidationError('Give a code or a recovery code', 'code')


class TwoFactorCodeSchema(_Strict):
    code = fields.Str(required=True, validate=TOTP_CODE)


class TwoFactorConfirmSchema(_Strict):
    password = fields.Str(required=True, validate=validate.Length(min=1, max=200))
    code = fields.Str(validate=TOTP_CODE)
    recovery_code = fields.Str(validate=validate.Length(min=8, max=20))


class RoleTwoFactorSchema(_Strict):
    required = fields.Bool(required=True, truthy={True}, falsy={False})


# --------------------------------------------------------------------------- assets
class _AssetFields(Schema):
    class Meta:
        unknown = EXCLUDE  # the asset form sends display-only fields too

    name = fields.Str(validate=validate.Length(min=1, max=100))
    name_ar = fields.Str(allow_none=True, validate=validate.Length(max=100))
    description = fields.Str(allow_none=True)
    useful_life_years = fields.Int(strict=False, validate=validate.Range(min=1, max=100))
    salvage_value = fields.Decimal(places=2, validate=validate.Range(min=0))
    asset_account_id = fields.Int(allow_none=True)
    accumulated_depreciation_account_id = fields.Int(allow_none=True)
    depreciation_expense_account_id = fields.Int(allow_none=True)
    cost_center_id = fields.Int(allow_none=True)
    project_id = fields.Int(allow_none=True)


class AssetCreateSchema(_AssetFields):
    name = fields.Str(required=True, validate=validate.Length(min=1, max=100))
    useful_life_years = fields.Int(required=True, strict=False, validate=validate.Range(min=1, max=100))
    purchase_date = fields.Date(required=True)
    purchase_cost = fields.Decimal(required=True, places=2, validate=validate.Range(min=0, min_inclusive=False))
    depreciation_method = fields.Str(load_default='straight_line',
                                     validate=validate.OneOf(['straight_line', 'declining_balance']))
    salvage_value = fields.Decimal(load_default=0, places=2, validate=validate.Range(min=0))


class AssetUpdateSchema(_AssetFields):
    """Purchase cost, date and method are fixed once the asset exists; only the
    fields sent are changed."""
    is_active = fields.Bool()


class DepreciationRunSchema(_Strict):
    period = fields.Str(validate=PERIOD)
