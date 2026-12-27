# backend/api/reports/statements.py
"""Core financial statements: trial balance, balance sheet, income statement, cash flow."""
from flask import request, jsonify, send_file
from sqlalchemy import func, and_, or_
from datetime import datetime, date, timedelta
from decimal import Decimal
from models import db, Account, AccountType, JournalEntry, JournalEntryLine
from utils.decorators import check_permission
from services import scope_service
from utils.query_params import parse_bool
from services.posting_service import base_currency_code
from .blueprint import reports_bp, validator
from .financial_data import build_trial_balance, build_balance_sheet, build_income_statement


@reports_bp.route('/trial-balance', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    as_of_date={'type': str},
    format={'type': str, 'choices': ['json', 'pdf', 'excel']}
)
@scope_service.organization_wide
def trial_balance():
    """Generate comprehensive trial balance report"""
    as_of_date_str = request.args.get('as_of_date', date.today().isoformat())
    report_format = request.args.get('format', 'json')
    
    try:
        as_of_date = datetime.strptime(as_of_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'message': 'Invalid date format. Use YYYY-MM-DD'}), 400

    response_data = build_trial_balance(as_of_date)

    if report_format == 'json':
        return jsonify(response_data)
    elif report_format == 'pdf':
        # Generate PDF report
        from services.report_generator import EnhancedReportGenerator
        generator = EnhancedReportGenerator()
        pdf_buffer = generator.generate_trial_balance_pdf(response_data)
        
        return send_file(
            pdf_buffer,
            as_attachment=True,
            download_name=f'trial_balance_{as_of_date.strftime("%Y%m%d")}.pdf',
            mimetype='application/pdf'
        )
    else:
        return jsonify({'message': 'Format not yet implemented'}), 501


@reports_bp.route('/balance-sheet', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    as_of_date={'type': str},
    comparative={'type': bool}
)
@scope_service.organization_wide
def balance_sheet():
    """Generate balance sheet (statement of financial position)"""
    as_of_date_str = request.args.get('as_of_date', date.today().isoformat())
    comparative = parse_bool(request.args.get('comparative', False))

    try:
        as_of_date = datetime.strptime(as_of_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'message': 'Invalid date format. Use YYYY-MM-DD'}), 400

    current_data = build_balance_sheet(as_of_date)
    total_assets = current_data['assets']['total_assets']
    total_liabilities = current_data['liabilities']['total_liabilities']
    total_equity = current_data['equity']['total_equity']
    difference = round(total_assets - (total_liabilities + total_equity), 2)

    response_data = {
        'report_info': {
            'report_name': 'Balance Sheet',
            'as_of_date': as_of_date.isoformat(),
            'generated_at': datetime.utcnow().isoformat(),
            'currency': base_currency_code(),
            'is_comparative': comparative
        },
        'current_period': current_data,
        'financial_position_summary': {
            'total_assets': total_assets,
            'total_liabilities': total_liabilities,
            'total_equity': total_equity,
            'debt_to_equity_ratio': (total_liabilities / total_equity) if total_equity != 0 else None,
            'equity_ratio': (total_equity / total_assets) if total_assets != 0 else None,
            'difference': difference,
            'balance_check': abs(difference) < 0.005
        }
    }

    if comparative:
        try:
            comparative_date = as_of_date.replace(year=as_of_date.year - 1)
        except ValueError:  # 29 February
            comparative_date = as_of_date - timedelta(days=365)
        comparative_data = build_balance_sheet(comparative_date)
        response_data['comparative_period'] = comparative_data
        response_data['comparative_date'] = comparative_date.isoformat()
        response_data['changes'] = {
            'assets_change': total_assets - comparative_data['assets']['total_assets'],
            'liabilities_change': total_liabilities - comparative_data['liabilities']['total_liabilities'],
            'equity_change': total_equity - comparative_data['equity']['total_equity']
        }

    return jsonify(response_data)


@reports_bp.route('/income-statement', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    start_date={'type': str, 'required': True},
    end_date={'type': str, 'required': True},
    comparative={'type': bool}
)
@scope_service.organization_wide
def income_statement():
    """Generate income statement (statement of activities for NGO)"""
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    comparative = parse_bool(request.args.get('comparative', False))

    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'message': 'Invalid date format. Use YYYY-MM-DD'}), 400

    if end_date <= start_date:
        return jsonify({'message': 'End date must be after start date'}), 400

    current = build_income_statement(start_date, end_date)
    total_revenue = current['revenues']['total_revenue']
    total_expenses = current['expenses']['total_expenses']
    net_income = current['net_income']
    by_function = current['expenses']['by_function']

    def ratio(part):
        return (part / total_expenses * 100) if total_expenses > 0 else 0

    response_data = {
        'report_info': {
            'report_name': 'Statement of Activities',
            'period': f"{start_date.isoformat()} to {end_date.isoformat()}",
            'generated_at': datetime.utcnow().isoformat(),
            'currency': base_currency_code()
        },
        'current_period': current,
        'financial_ratios': {
            'program_expense_ratio': ratio(by_function['program_services']),
            'fundraising_ratio': ratio(by_function['fundraising']),
            'admin_ratio': ratio(by_function['management_general']),
            'revenue_efficiency': (net_income / total_revenue * 100) if total_revenue > 0 else 0
        }
    }

    if comparative:
        def last_year(day):
            try:
                return day.replace(year=day.year - 1)
            except ValueError:  # 29 February
                return day.replace(year=day.year - 1, day=28)
        comparative_start, comparative_end = last_year(start_date), last_year(end_date)
        previous = build_income_statement(comparative_start, comparative_end)
        comp_revenue = previous['revenues']['total_revenue']
        comp_expenses = previous['expenses']['total_expenses']
        comp_net = previous['net_income']
        response_data['comparative_period'] = {
            'period': f"{comparative_start.isoformat()} to {comparative_end.isoformat()}",
            'total_revenue': comp_revenue,
            'total_expenses': comp_expenses,
            'net_income': comp_net
        }
        response_data['growth_analysis'] = {
            'revenue_growth': ((total_revenue - comp_revenue) / comp_revenue * 100) if comp_revenue > 0 else None,
            'expense_growth': ((total_expenses - comp_expenses) / comp_expenses * 100) if comp_expenses > 0 else None,
            'net_income_change': net_income - comp_net
        }

    return jsonify(response_data)


@reports_bp.route('/cash-flow', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    start_date={'type': str, 'required': True},
    end_date={'type': str, 'required': True}
)
@scope_service.organization_wide
def cash_flow_statement():
    """Generate cash flow statement"""
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    
    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'message': 'Invalid date format. Use YYYY-MM-DD'}), 400
    
    # Get cash accounts (accounts with 'cash' or 'bank' in name)
    cash_accounts = Account.query.filter(
        and_(
            Account.account_type == AccountType.ASSET,
            Account.is_active == True,
            or_(
                Account.name.ilike('%cash%'),
                Account.name.ilike('%bank%')
            )
        )
    ).all()
    
    if not cash_accounts:
        return jsonify({'message': 'No cash accounts found'}), 400
    
    cash_account_ids = [acc.id for acc in cash_accounts]
    
    # Calculate opening cash balance
    opening_balance = db.session.query(
        func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit)
    ).join(JournalEntry).filter(
        and_(
            JournalEntryLine.account_id.in_(cash_account_ids),
            JournalEntry.entry_date < start_date,
            JournalEntry.is_posted == True
        )
    ).scalar() or Decimal('0')
    
    # Get all cash movements during the period
    cash_movements = db.session.query(
        JournalEntryLine.base_debit,
        JournalEntryLine.base_credit,
        JournalEntry.entry_date,
        JournalEntry.description,
        Account.name.label('other_account_name'),
        Account.account_type.label('other_account_type')
    ).join(JournalEntry).join(
        Account, JournalEntryLine.account_id == Account.id
    ).filter(
        and_(
            JournalEntry.entry_date.between(start_date, end_date),
            JournalEntry.is_posted == True,
            # Get the corresponding lines (not the cash account lines)
            JournalEntryLine.journal_entry_id.in_(
                db.session.query(JournalEntryLine.journal_entry_id).filter(
                    JournalEntryLine.account_id.in_(cash_account_ids)
                )
            ),
            ~JournalEntryLine.account_id.in_(cash_account_ids)
        )
    ).all()
    
    # Classify cash flows
    operating_activities = []
    investing_activities = []
    financing_activities = []
    
    operating_total = Decimal('0')
    investing_total = Decimal('0')
    financing_total = Decimal('0')
    
    for movement in cash_movements:
        # Determine cash effect (opposite of the other account)
        cash_effect = movement.base_credit - movement.base_debit
        
        activity_item = {
            'description': movement.other_account_name,
            'amount': float(cash_effect),
            'date': movement.entry_date.isoformat()
        }
        
        # Classify based on account type and name
        account_name_lower = movement.other_account_name.lower()
        account_type = movement.other_account_type
        
        if account_type in [AccountType.REVENUE, AccountType.EXPENSE] or \
           any(keyword in account_name_lower for keyword in ['receivable', 'payable', 'accrued', 'inventory']):
            # Operating activities
            operating_activities.append(activity_item)
            operating_total += cash_effect
        elif 'equipment' in account_name_lower or 'asset' in account_name_lower or 'investment' in account_name_lower:
            # Investing activities
            investing_activities.append(activity_item)
            investing_total += cash_effect
        else:
            # Financing activities (loans, equity, etc.)
            financing_activities.append(activity_item)
            financing_total += cash_effect
    
    # Calculate net change and closing balance
    net_change = operating_total + investing_total + financing_total
    closing_balance = opening_balance + net_change
    
    # Verify closing balance
    actual_closing_balance = db.session.query(
        func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit)
    ).join(JournalEntry).filter(
        and_(
            JournalEntryLine.account_id.in_(cash_account_ids),
            JournalEntry.entry_date <= end_date,
            JournalEntry.is_posted == True
        )
    ).scalar() or Decimal('0')
    
    return jsonify({
        'report_info': {
            'report_name': 'Statement of Cash Flows',
            'period': f"{start_date.isoformat()} to {end_date.isoformat()}",
            'generated_at': datetime.utcnow().isoformat(),
            'currency': base_currency_code()
        },
        'cash_flow_summary': {
            'opening_cash_balance': float(opening_balance),
            'cash_from_operating': float(operating_total),
            'cash_from_investing': float(investing_total),
            'cash_from_financing': float(financing_total),
            'net_change_in_cash': float(net_change),
            'closing_cash_balance': float(closing_balance),
            'closing_balance_verification': float(actual_closing_balance),
            'reconciliation_difference': float(closing_balance - actual_closing_balance)
        },
        'operating_activities': operating_activities,
        'investing_activities': investing_activities,
        'financing_activities': financing_activities
    })
