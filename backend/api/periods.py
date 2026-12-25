# backend/api/periods.py
"""Fiscal years and accounting periods (G10). See services.period_service."""
from datetime import datetime

from flask import Blueprint, g, jsonify, request

from models import db, AccountingPeriod, Account, FiscalYear
from services import period_service
from services.posting_service import PostingError
from utils.decorators import check_permission

periods_bp = Blueprint('periods', __name__)


def _date(value, field):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise PostingError(f'{field} must be a date (YYYY-MM-DD)')


def _serialize_period(period):
    return {
        'id': period.id,
        'fiscal_year_id': period.fiscal_year_id,
        'period_number': period.period_number,
        'name': period.name,
        'start_date': period.start_date.isoformat(),
        'end_date': period.end_date.isoformat(),
        'status': period.status,
        'closed_at': period.closed_at.isoformat() if period.closed_at else None,
    }


def _serialize_year(year, with_periods=True):
    body = {
        'id': year.id,
        'name': year.name,
        'start_date': year.start_date.isoformat(),
        'end_date': year.end_date.isoformat(),
        'status': year.status,
        'closed_at': year.closed_at.isoformat() if year.closed_at else None,
        'closing_entry': ({'id': year.closing_entry.id, 'entry_number': year.closing_entry.entry_number}
                          if year.closing_entry else None),
    }
    if with_periods:
        body['periods'] = [_serialize_period(p) for p in year.periods]
    return body


def _failed(error):
    db.session.rollback()
    return jsonify({'message': error.message}), error.status


@periods_bp.route('', methods=['GET'])
@check_permission('period_read')
def list_fiscal_years():
    years = FiscalYear.query.order_by(FiscalYear.start_date.desc()).all()
    return jsonify({'fiscal_years': [_serialize_year(y) for y in years]})


@periods_bp.route('', methods=['POST'])
@check_permission('period_manage')
def create_fiscal_year():
    data = request.get_json(silent=True) or {}
    try:
        name = (data.get('name') or '').strip()
        if not name:
            raise PostingError('name is required')
        year = period_service.create_fiscal_year(
            name, _date(data.get('start_date'), 'start_date'), _date(data.get('end_date'), 'end_date'),
            g.current_user)
    except PostingError as error:
        return _failed(error)
    db.session.commit()
    return jsonify(_serialize_year(year)), 201


@periods_bp.route('/<int:year_id>', methods=['GET'])
@check_permission('period_read')
def get_fiscal_year(year_id):
    return jsonify(_serialize_year(FiscalYear.query.get_or_404(year_id)))


@periods_bp.route('/<int:year_id>/closing-preview', methods=['GET'])
@check_permission('period_read')
def closing_preview(year_id):
    """The closing entry the year-end close would post, without posting it."""
    year = FiscalYear.query.get_or_404(year_id)
    try:
        lines, surplus = period_service.closing_lines(year)
    except PostingError as error:
        return _failed(error)
    accounts = {a.id: a for a in Account.query.filter(Account.id.in_([l['account_id'] for l in lines] or [-1]))}
    return jsonify({
        'fiscal_year': year.name,
        'surplus': float(surplus),
        'pending_entries': period_service.pending_entries(year.start_date, year.end_date),
        'lines': [{
            'account_id': l['account_id'],
            'account_code': accounts[l['account_id']].code,
            'account_name': accounts[l['account_id']].name,
            'debit_amount': float(l['debit_amount']),
            'credit_amount': float(l['credit_amount']),
        } for l in lines],
    })


@periods_bp.route('/<int:year_id>/close', methods=['POST'])
@check_permission('year_end_close')
def close_fiscal_year(year_id):
    year = FiscalYear.query.get_or_404(year_id)
    try:
        entry, surplus = period_service.close_fiscal_year(year, g.current_user)
    except PostingError as error:
        return _failed(error)
    db.session.commit()
    body = _serialize_year(year)
    body['surplus'] = float(surplus)
    body['message'] = (f'Fiscal year {year.name} closed with closing entry {entry.entry_number}'
                       if entry else f'Fiscal year {year.name} closed (no revenue or expense to close)')
    return jsonify(body)


def _change_period(period_id, status):
    period = AccountingPeriod.query.get_or_404(period_id)
    try:
        period_service.set_period_status(period, status, g.current_user)
    except PostingError as error:
        return _failed(error)
    db.session.commit()
    return jsonify(_serialize_period(period))


@periods_bp.route('/periods/<int:period_id>/close', methods=['POST'])
@check_permission('period_manage')
def close_period(period_id):
    return _change_period(period_id, 'closed')


@periods_bp.route('/periods/<int:period_id>/reopen', methods=['POST'])
@check_permission('period_manage')
def reopen_period(period_id):
    return _change_period(period_id, 'open')


@periods_bp.route('/periods/<int:period_id>/lock', methods=['POST'])
@check_permission('period_manage')
def lock_period(period_id):
    return _change_period(period_id, 'locked')
