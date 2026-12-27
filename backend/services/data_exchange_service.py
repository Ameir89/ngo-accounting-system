# backend/services/data_exchange_service.py

import pandas as pd
import json
import io
from io import StringIO, BytesIO
from datetime import datetime
from decimal import Decimal
from models import (
    AccountType, db, Account, JournalEntry, JournalEntryLine, JournalEntryType, Supplier,
    Grant, Project, CostCenter, User
)
from services.audit_service import log_audit_trail

# Errors whose text describes the file and is safe to show (Phase 7, security
# guide gap 10). Anything else (database errors, bugs) is logged and answered
# with the request id only: its text can contain SQL, paths or data.
USER_FACING_ERRORS = (ValueError, KeyError, TypeError, UnicodeDecodeError, pd.errors.ParserError,
                      pd.errors.EmptyDataError)


def safe_error_text(error, default='could not be processed'):
    if isinstance(error, USER_FACING_ERRORS):
        if isinstance(error, KeyError):
            return f'missing value {error}'
        return str(error)[:300]
    from utils.error_handlers import internal_error_reference
    from flask import has_request_context
    reference = internal_error_reference(error) if has_request_context() else None
    return f'{default} (reference {reference})' if reference else default


class DataExchangeService:
    """Service for importing and exporting data"""
    
    @staticmethod
    def import_chart_of_accounts(file_content, file_type='csv'):
        """Import chart of accounts from CSV or Excel file"""
        try:
            if isinstance(file_content, bytes) and file_type == 'csv':
                file_content = file_content.decode('utf-8-sig')
            # Parse file based on type
            if file_type == 'csv':
                df = pd.read_csv(StringIO(file_content))
            elif file_type == 'excel':
                df = pd.read_excel(BytesIO(file_content))
            else:
                raise ValueError("Unsupported file type")
            
            # Validate required columns
            required_columns = ['code', 'name', 'account_type']
            missing_columns = [col for col in required_columns if col not in df.columns]
            if missing_columns:
                return {'success': False, 'error': f'Missing columns: {missing_columns}'}
            
            # Validate data
            validation_errors = DataExchangeService._validate_accounts_data(df)
            if validation_errors:
                return {'success': False, 'errors': validation_errors}
            
            # Import accounts
            imported_count = 0
            updated_count = 0
            errors = []
            
            # Sort by level or parent relationships to ensure proper hierarchy
            df = df.sort_values(['parent_code', 'code'], na_position='first')
            
            for index, row in df.iterrows():
                try:
                    # Check if account exists
                    existing_account = Account.query.filter_by(code=row['code']).first()
                    
                    if existing_account:
                        # Update existing account
                        existing_account.name = row['name']
                        existing_account.name_ar = row.get('name_ar')
                        existing_account.description = row.get('description')
                        updated_count += 1
                        
                        log_audit_trail('accounts', existing_account.id, 'UPDATE', 
                                      old_values={'name': existing_account.name}, 
                                      new_values={'name': row['name']})
                    else:
                        # Create new account
                        parent_id = None
                        level = 0
                        
                        if pd.notna(row.get('parent_code')):
                            parent_account = Account.query.filter_by(code=row['parent_code']).first()
                            if parent_account:
                                parent_id = parent_account.id
                                level = parent_account.level + 1
                        
                        account = Account(
                            code=row['code'],
                            name=row['name'],
                            name_ar=row.get('name_ar'),
                            account_type=AccountType(row['account_type']),
                            parent_id=parent_id,
                            level=level,
                            description=row.get('description')
                        )
                        
                        db.session.add(account)
                        imported_count += 1
                        
                        log_audit_trail('accounts', account.id, 'INSERT', 
                                      new_values={'code': account.code, 'name': account.name})
                
                except Exception as e:
                    errors.append(f"Row {index + 2}: {safe_error_text(e)}")
            
            if not errors:
                db.session.commit()
            else:
                db.session.rollback()
                return {'success': False, 'errors': errors}
            
            return {
                'success': True,
                'imported': imported_count,
                'updated': updated_count,
                'total_processed': len(df)
            }
            
        except Exception as e:
            db.session.rollback()
            return {'success': False, 'error': safe_error_text(e, 'The file could not be imported')}
    
    @staticmethod
    def import_journal_entries(file_content, file_type='csv', user=None):
        """Import journal entries as DRAFTS (source='import').

        Each entry is checked with the same rules as the API (balanced,
        postable accounts, currency/rate) and then follows the normal review
        workflow; nothing is posted by an import. All or nothing: any error
        rolls the whole file back.
        """
        from api.journals import _validate_entry_payload
        from utils.numbering import next_number

        try:
            if isinstance(file_content, bytes) and file_type == 'csv':
                file_content = file_content.decode('utf-8-sig')
            if file_type == 'csv':
                df = pd.read_csv(StringIO(file_content))
            else:
                df = pd.read_excel(BytesIO(file_content))

            required_columns = ['entry_date', 'description', 'account_code', 'debit_amount', 'credit_amount']
            missing_columns = [col for col in required_columns if col not in df.columns]
            if missing_columns:
                return {'success': False, 'error': f'Missing columns: {missing_columns}'}
            df = df.fillna({'debit_amount': 0, 'credit_amount': 0})

            grouped = df.groupby('entry_number' if 'entry_number' in df.columns else ['entry_date', 'description'],
                                 sort=False)
            imported, errors = [], []
            for group_key, group_df in grouped:
                first_row = group_df.iloc[0]
                lines = []
                for _, row in group_df.iterrows():
                    account = Account.query.filter_by(code=str(row['account_code']).strip()).first()
                    if not account:
                        errors.append(f"Entry {group_key}: account code {row['account_code']} not found")
                        continue
                    lines.append({'account_id': account.id,
                                  'description': row.get('line_description') if 'line_description' in df.columns else None,
                                  'debit_amount': str(row['debit_amount'] or 0),
                                  'credit_amount': str(row['credit_amount'] or 0)})
                payload = {'entry_date': pd.to_datetime(first_row['entry_date']).date().isoformat(),
                           'description': str(first_row['description']), 'lines': lines}
                if 'reference_number' in df.columns and not pd.isna(first_row['reference_number']):
                    payload['reference_number'] = str(first_row['reference_number'])
                values, error = _validate_entry_payload(payload)
                if error:
                    errors.append(f"Entry {group_key}: {error[0]['message']}")
                    continue
                number = next_number(JournalEntry.entry_number, f"JE{values['entry_date'].strftime('%Y%m')}", 4)
                entry = JournalEntry(
                    entry_number=number, entry_date=values['entry_date'], description=values['description'],
                    entry_type=JournalEntryType.MANUAL, source='import', status='draft',
                    reference_number=values['reference_number'],
                    total_debit=values['total_debit'], total_credit=values['total_credit'],
                    currency_id=values['currency'].id, exchange_rate=values['exchange_rate'],
                    created_by=user.id)
                db.session.add(entry)
                db.session.flush()
                for line in values['lines']:
                    entry.lines.append(JournalEntryLine(**line))
                db.session.flush()
                imported.append(number)

            if errors:
                db.session.rollback()
                return {'success': False, 'errors': errors}
            log_audit_trail('journal_entries', 0, 'IMPORT', new_values={'entries': imported},
                            user_id=user.id, commit=False)
            db.session.commit()
            return {'success': True, 'imported_entries': len(imported), 'total_processed': len(grouped),
                    'entry_numbers': imported}

        except Exception as e:
            db.session.rollback()
            return {'success': False, 'error': safe_error_text(e, 'The file could not be imported')}
    
    @staticmethod
    def export_trial_balance(as_of_date, format='excel'):
        """Export trial balance data"""
        # Get trial balance data (similar to reports API)
        trial_balance_data = DataExchangeService._get_trial_balance_data(as_of_date)
        
        if format == 'excel':
            return DataExchangeService._export_to_excel(trial_balance_data, 'trial_balance')
        elif format == 'csv':
            return DataExchangeService._export_to_csv(trial_balance_data)
        else:
            return DataExchangeService._export_to_json(trial_balance_data)
    
    # Trial balance export helpers

    EXPORT_COLUMNS = [
        ('account_code', 'Account Code'), ('account_name', 'Account Name'),
        ('account_type', 'Type'), ('debit_amount', 'Debit'), ('credit_amount', 'Credit'),
    ]

    @staticmethod
    def _get_trial_balance_data(as_of_date):
        """Rows of the trial balance report (same numbers as /reports/trial-balance)."""
        from api.reports import build_trial_balance
        report = build_trial_balance(as_of_date)
        rows = [{key: account[key] for key, _label in DataExchangeService.EXPORT_COLUMNS}
                for account in report['all_accounts']]
        rows.append({'account_code': '', 'account_name': 'TOTAL', 'account_type': '',
                     'debit_amount': report['summary']['total_debit'],
                     'credit_amount': report['summary']['total_credit']})
        return rows

    @staticmethod
    def _rows_to_frame(rows):
        columns = DataExchangeService.EXPORT_COLUMNS
        frame = pd.DataFrame(rows, columns=[key for key, _label in columns])
        return frame.rename(columns=dict(columns))

    @staticmethod
    def _export_to_excel(rows, sheet_name):
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
            DataExchangeService._rows_to_frame(rows).to_excel(writer, sheet_name=sheet_name[:31], index=False)
        buffer.seek(0)
        return buffer

    @staticmethod
    def _export_to_csv(rows):
        text = DataExchangeService._rows_to_frame(rows).to_csv(index=False)
        # BOM so that Excel opens Arabic account names correctly
        return io.BytesIO(text.encode('utf-8-sig'))

    @staticmethod
    def _export_to_json(rows):
        return io.BytesIO(json.dumps(rows, ensure_ascii=False, default=str).encode('utf-8'))

    @staticmethod
    def _validate_accounts_data(df):
        """Validate accounts data before import"""
        errors = []
        
        # Check for duplicate codes
        duplicate_codes = df[df.duplicated(['code'], keep=False)]['code'].unique()
        if len(duplicate_codes) > 0:
            errors.append(f"Duplicate account codes: {duplicate_codes.tolist()}")
        
        # Validate account types
        valid_types = ['asset', 'liability', 'equity', 'revenue', 'expense']
        invalid_types = df[~df['account_type'].isin(valid_types)]['account_type'].unique()
        if len(invalid_types) > 0:
            errors.append(f"Invalid account types: {invalid_types.tolist()}")
        
        # Check parent codes exist (if specified)
        parent_codes = df['parent_code'].dropna().unique()
        existing_codes = Account.query.with_entities(Account.code).all()
        existing_codes = [code[0] for code in existing_codes]
        all_codes = df['code'].tolist() + existing_codes
        
        missing_parents = [code for code in parent_codes if code not in all_codes]
        if missing_parents:
            errors.append(f"Parent codes not found: {missing_parents}")
        
        return errors
    
    @staticmethod
    def _generate_entry_number():
        """Generate unique journal entry number"""
        today = datetime.now()
        count = JournalEntry.query.filter(
            JournalEntry.entry_date == today.date()
        ).count()
        return f"IMP{today.strftime('%Y%m%d')}{count + 1:04d}"