// frontend/src/components/Settings/AccountingPeriodsSettings.jsx
// Fiscal years, monthly accounting periods, the year-end close and the FX
// revaluation tool, against /fiscal-years and /currencies/revaluation.
import { AlertTriangle, Lock, Plus, RefreshCw, Unlock } from 'lucide-react';
import { useState } from 'react';
import toast from 'react-hot-toast';
import { useAuth } from '../../contexts/AuthContext';
import { useLanguage } from '../../contexts/LanguageContext';
import {
  useChangePeriodStatus,
  useCloseFiscalYear,
  useClosingPreview,
  useCreateFiscalYear,
  useFiscalYears,
  useFxRevaluation,
} from '../../hooks/useApi/accounting';
import { useOrganizationSettings } from '../../hooks/useApi/admin';
import { useCurrencies } from '../../hooks/useApi/other';
import ErrorMessage from '../UI/ErrorMessage';
import LoadingSpinner from '../UI/LoadingSpinner';
import Modal from '../UI/Modal';

const todayIso = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

const PERIOD_BADGES = { open: 'badge-success', closed: 'badge-warning', locked: 'badge-danger' };
const PERIOD_LABELS = { open: 'Open', closed: 'Closed', locked: 'Locked' };

const StatusBadge = ({ status }) => {
  const { t } = useLanguage();
  return <span className={`badge ${PERIOD_BADGES[status] || 'badge-gray'}`}>{t(PERIOD_LABELS[status] || status)}</span>;
};

const Field = ({ label, children, hint }) => (
  <div>
    <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">{label}</label>
    {children}
    {hint && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{hint}</p>}
  </div>
);

// The base currency code (from organization settings when readable) for amounts.
const useBaseCurrency = () => {
  const { hasPermission } = useAuth();
  const { data } = useOrganizationSettings({ enabled: hasPermission('organization_read') });
  return data?.financial_settings?.base_currency?.code;
};

// ---------------------------------------------------------------- Create year
const CreateFiscalYearForm = ({ onDone }) => {
  const { t } = useLanguage();
  const createYear = useCreateFiscalYear();
  const year = new Date().getFullYear();
  const [form, setForm] = useState({ name: `FY${year}`, start_date: `${year}-01-01`, end_date: `${year}-12-31` });
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.name.trim()) {
      toast.error(t('Name is required'));
      return;
    }
    if (form.end_date <= form.start_date) {
      toast.error(t('The end date must be after the start date'));
      return;
    }
    try {
      await createYear.mutateAsync({ ...form, name: form.name.trim() });
      onDone();
    } catch {
      // Reported by the api.js interceptor (409 when the dates overlap a year)
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {t('Monthly accounting periods are created for the year, all open.')}
      </p>
      <Field label={`${t('Name')} *`}>
        <input type="text" value={form.name} onChange={set('name')} className="form-input mt-1" required maxLength={50} />
      </Field>
      <div className="grid grid-cols-2 gap-4">
        <Field label={`${t('Start Date')} *`}>
          <input type="date" value={form.start_date} onChange={set('start_date')} className="form-input mt-1" required />
        </Field>
        <Field label={`${t('End Date')} *`}>
          <input type="date" value={form.end_date} onChange={set('end_date')} className="form-input mt-1" required />
        </Field>
      </div>
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onDone} className="btn-secondary" disabled={createYear.isLoading}>{t('cancel')}</button>
        <button type="submit" className="btn-primary" disabled={createYear.isLoading}>
          {createYear.isLoading ? t('saving...') : t('Create Fiscal Year')}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- Year-end close
const YearEndClose = ({ year, onDone }) => {
  const { t, formatCurrency } = useLanguage();
  const currency = useBaseCurrency();
  const money = (amount) => formatCurrency(amount, currency);
  const preview = useClosingPreview(year.id);
  const closeYear = useCloseFiscalYear();

  const pending = Object.entries(preview.data?.pending_entries || {}).filter(([, count]) => count > 0);
  const lines = preview.data?.lines || [];
  const surplus = preview.data?.surplus || 0;

  const handleClose = async () => {
    if (!window.confirm(t(`Close fiscal year ${year.name}? The closing entry is posted and every period is locked. This cannot be undone.`))) {
      return;
    }
    try {
      await closeYear.mutateAsync(year.id);
      onDone();
    } catch {
      // Reported by the api.js interceptor (409 lists unposted entries)
    }
  };

  if (preview.isLoading) return <LoadingSpinner size="md" message={t('loading')} />;
  if (preview.isError) {
    return <ErrorMessage message={preview.error?.response?.data?.message || t('Failed to load the closing preview')} onRetry={() => preview.refetch()} />;
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {t('Revenue and expense balances are closed to the net assets account set in the organization settings. All periods of the year are then locked.')}
      </p>

      <div className="rounded-lg bg-gray-50 dark:bg-gray-700 p-4 flex justify-between text-sm">
        <span className="font-medium">{surplus >= 0 ? t('Surplus for the year') : t('Deficit for the year')}</span>
        <span className="font-semibold">{money(surplus)}</span>
      </div>

      {pending.length > 0 && (
        <div className="rounded-md border border-yellow-200 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-800 dark:bg-yellow-900/20 dark:text-yellow-300 flex">
          <AlertTriangle className="h-4 w-4 mr-2 mt-0.5 flex-shrink-0" />
          <div>
            <p className="font-medium">{t('Unposted entries in this year must be posted or deleted first:')}</p>
            <p>{pending.map(([status, count]) => `${count} ${status}`).join(', ')}</p>
          </div>
        </div>
      )}

      {lines.length > 0 ? (
        <div className="overflow-x-auto max-h-72">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="px-3 py-2 text-left">{t('Account')}</th>
                <th className="px-3 py-2 text-right">{t('Debit')}</th>
                <th className="px-3 py-2 text-right">{t('Credit')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
              {lines.map((line) => (
                <tr key={line.account_id}>
                  <td className="px-3 py-2">{line.account_code} - {line.account_name}</td>
                  <td className="px-3 py-2 text-right">{line.debit_amount > 0 ? money(line.debit_amount) : '-'}</td>
                  <td className="px-3 py-2 text-right">{line.credit_amount > 0 ? money(line.credit_amount) : '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-gray-500 text-center py-4">{t('No revenue or expense balances to close.')}</p>
      )}

      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onDone} className="btn-secondary" disabled={closeYear.isLoading}>{t('cancel')}</button>
        <button type="button" onClick={handleClose} className="btn-danger" disabled={closeYear.isLoading || pending.length > 0}>
          {closeYear.isLoading ? t('Closing...') : t('Close Fiscal Year')}
        </button>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- Periods list
const FiscalYearsSection = () => {
  const { t, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canManage = hasPermission('period_manage');
  const canCloseYear = hasPermission('year_end_close');
  const yearsQuery = useFiscalYears();
  const changePeriod = useChangePeriodStatus();
  const [creating, setCreating] = useState(false);
  const [closingYear, setClosingYear] = useState(null);

  const handlePeriod = async (period, action) => {
    if (action === 'lock' && !window.confirm(t(`Lock ${period.name}? A locked period can never be reopened.`))) return;
    try {
      await changePeriod.mutateAsync({ periodId: period.id, action });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const years = yearsQuery.data || [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Fiscal Years & Periods')}</h3>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            {t('Entries can only be posted into open periods. Closed periods can be reopened; locked periods cannot.')}
          </p>
        </div>
        {canManage && (
          <button type="button" onClick={() => setCreating(true)} className="btn-primary flex items-center">
            <Plus className="h-4 w-4 mr-2" />
            {t('New Fiscal Year')}
          </button>
        )}
      </div>

      {yearsQuery.isLoading ? (
        <LoadingSpinner size="md" message={t('loading')} />
      ) : yearsQuery.isError ? (
        <ErrorMessage message={yearsQuery.error?.response?.data?.message || t('Failed to load fiscal years')} onRetry={() => yearsQuery.refetch()} />
      ) : years.length === 0 ? (
        <p className="text-sm text-gray-500 text-center py-6 border rounded-lg dark:border-gray-700">
          {t('No fiscal years yet.')} {canManage && t('Create one to start controlling accounting periods.')}
        </p>
      ) : (
        years.map((year) => (
          <div key={year.id} className="border rounded-lg dark:border-gray-700">
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 bg-gray-50 dark:bg-gray-700 rounded-t-lg">
              <div className="flex items-center gap-3">
                <span className="font-medium text-gray-900 dark:text-white">{year.name}</span>
                <span className="text-sm text-gray-500 dark:text-gray-400">{formatDate(year.start_date)} - {formatDate(year.end_date)}</span>
                <StatusBadge status={year.status} />
              </div>
              <div className="flex items-center gap-3 text-sm">
                {year.closing_entry && (
                  <span className="text-gray-500 dark:text-gray-400">{t('Closing entry')}: {year.closing_entry.entry_number}</span>
                )}
                {year.status === 'open' && canCloseYear && (
                  <button type="button" onClick={() => setClosingYear(year)} className="btn-secondary btn-sm">
                    {t('Year-end Close')}
                  </button>
                )}
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                  {(year.periods || []).map((period) => (
                    <tr key={period.id}>
                      <td className="px-4 py-2 w-12 text-gray-500">{period.period_number}</td>
                      <td className="px-4 py-2 text-gray-900 dark:text-white">{period.name}</td>
                      <td className="px-4 py-2 text-gray-500 dark:text-gray-400">{formatDate(period.start_date)} - {formatDate(period.end_date)}</td>
                      <td className="px-4 py-2"><StatusBadge status={period.status} /></td>
                      <td className="px-4 py-2 text-right whitespace-nowrap">
                        {canManage && period.status === 'open' && (
                          <button type="button" disabled={changePeriod.isLoading} onClick={() => handlePeriod(period, 'close')} className="text-yellow-700 hover:text-yellow-900 dark:text-yellow-400 mr-3">
                            {t('Close')}
                          </button>
                        )}
                        {canManage && period.status === 'closed' && (
                          <button type="button" disabled={changePeriod.isLoading} onClick={() => handlePeriod(period, 'reopen')} className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400 mr-3 inline-flex items-center">
                            <Unlock className="h-3 w-3 mr-1" />{t('Reopen')}
                          </button>
                        )}
                        {canManage && period.status !== 'locked' && (
                          <button type="button" disabled={changePeriod.isLoading} onClick={() => handlePeriod(period, 'lock')} className="text-red-600 hover:text-red-900 dark:text-red-400 inline-flex items-center">
                            <Lock className="h-3 w-3 mr-1" />{t('Lock')}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))
      )}

      <Modal isOpen={creating} onClose={() => setCreating(false)} title={t('New Fiscal Year')}>
        {creating && <CreateFiscalYearForm onDone={() => setCreating(false)} />}
      </Modal>
      <Modal isOpen={!!closingYear} onClose={() => setClosingYear(null)} title={`${t('Year-end Close')} ${closingYear?.name || ''}`} size="lg">
        {closingYear && <YearEndClose year={closingYear} onDone={() => setClosingYear(null)} />}
      </Modal>
    </div>
  );
};

// ---------------------------------------------------------------- FX revaluation
const FxRevaluationSection = () => {
  const { t, formatCurrency } = useLanguage();
  const { hasPermission } = useAuth();
  const baseCurrency = useBaseCurrency();
  const currenciesQuery = useCurrencies({ is_active: true }, { enabled: hasPermission('currency_read') });
  const revalue = useFxRevaluation();
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const [rates, setRates] = useState({});
  const [preview, setPreview] = useState(null);

  const foreign = (currenciesQuery.data?.currencies || []).filter((c) => !c.is_base_currency);
  const money = (amount, code = baseCurrency) => formatCurrency(amount, code);

  const buildPayload = (dryRun) => {
    const overrides = {};
    Object.entries(rates).forEach(([code, value]) => {
      if (String(value).trim() !== '') overrides[code] = Number(value);
    });
    return { as_of_date: asOfDate, dry_run: dryRun, ...(Object.keys(overrides).length ? { rates: overrides } : {}) };
  };

  const invalidRate = Object.values(rates).some((v) => String(v).trim() !== '' && !(Number(v) > 0));

  const runPreview = async () => {
    try {
      const response = await revalue.mutateAsync(buildPayload(true));
      setPreview({ ...response.data, payloadKey: JSON.stringify(buildPayload(false)) });
    } catch {
      setPreview(null);
    }
  };

  const runPost = async () => {
    if (!window.confirm(t(`Post the FX revaluation as of ${asOfDate}?`))) return;
    try {
      const response = await revalue.mutateAsync(buildPayload(false));
      setPreview(response.data);
    } catch {
      // Reported by the api.js interceptor (e.g. 409 for a closed period)
    }
  };

  const previewIsCurrent = preview?.dry_run && preview.payloadKey === JSON.stringify(buildPayload(false));
  const hasDifferences = (preview?.currencies || []).some((c) => Math.abs(c.net_difference || 0) >= 0.005);

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('FX Revaluation')}</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {t('Revalues foreign-currency asset and liability balances to the rate on the chosen date and posts the gain or loss. Rates default to the latest stored exchange rate; enter a rate to override it.')}
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
        <Field label={t('As of date')}>
          <input type="date" value={asOfDate} onChange={(e) => setAsOfDate(e.target.value)} className="form-input mt-1" />
        </Field>
        {foreign.map((c) => (
          <Field key={c.code} label={`${c.code} ${t('rate')}`} hint={`${t('Latest stored')}: ${c.latest_rate}${c.last_rate_update ? ` (${c.last_rate_update})` : ''}`}>
            <input
              type="number"
              min="0"
              step="any"
              value={rates[c.code] ?? ''}
              onChange={(e) => setRates((prev) => ({ ...prev, [c.code]: e.target.value }))}
              className="form-input mt-1"
              placeholder={t('Stored rate')}
            />
          </Field>
        ))}
      </div>
      {invalidRate && <p className="text-sm text-red-600">{t('Rates must be positive numbers.')}</p>}

      <div className="flex gap-3">
        <button type="button" onClick={runPreview} disabled={revalue.isLoading || !asOfDate || invalidRate} className="btn-secondary flex items-center">
          <RefreshCw className="h-4 w-4 mr-2" />
          {revalue.isLoading && revalue.variables?.dry_run ? t('Calculating...') : t('Preview')}
        </button>
        <button type="button" onClick={runPost} disabled={revalue.isLoading || !previewIsCurrent || !hasDifferences} className="btn-primary" title={t('Preview first')}>
          {revalue.isLoading && !revalue.variables?.dry_run ? t('Posting...') : t('Post Revaluation')}
        </button>
      </div>

      {preview && (
        <div className="space-y-3">
          <p className="text-sm text-gray-500">
            {preview.dry_run ? t('Preview as of') : t('Posted as of')} {preview.as_of_date}
          </p>
          {(preview.currencies || []).length === 0 ? (
            <p className="text-sm text-gray-500 text-center py-4 border rounded-lg dark:border-gray-700">
              {t('No foreign-currency balances to revalue.')}
            </p>
          ) : (
            preview.currencies.map((cur) => (
              <div key={cur.currency} className="border rounded-lg dark:border-gray-700">
                <div className="flex justify-between px-4 py-2 bg-gray-50 dark:bg-gray-700 rounded-t-lg text-sm">
                  <span className="font-medium">{cur.currency} @ {cur.rate}</span>
                  <span>
                    {t('Net difference')}: <span className={cur.net_difference < 0 ? 'text-red-600' : 'text-green-700 dark:text-green-400'}>{money(cur.net_difference)}</span>
                    {cur.entry && <span className="ml-3 text-gray-500">{t('Entry')} {cur.entry.entry_number}</span>}
                  </span>
                </div>
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-gray-500">
                      <th className="px-4 py-1 text-left">{t('Account')}</th>
                      <th className="px-4 py-1 text-right">{t('Foreign balance')}</th>
                      <th className="px-4 py-1 text-right">{t('Carried')}</th>
                      <th className="px-4 py-1 text-right">{t('Revalued')}</th>
                      <th className="px-4 py-1 text-right">{t('Difference')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                    {(cur.accounts || []).map((acc) => (
                      <tr key={acc.account_code}>
                        <td className="px-4 py-1">{acc.account_code}</td>
                        <td className="px-4 py-1 text-right">{money(acc.foreign_balance, cur.currency)}</td>
                        <td className="px-4 py-1 text-right">{money(acc.carried_base)}</td>
                        <td className="px-4 py-1 text-right">{money(acc.revalued_base)}</td>
                        <td className="px-4 py-1 text-right">{money(acc.difference)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
};

const AccountingPeriodsSettings = () => {
  const { hasPermission } = useAuth();
  return (
    <div className="space-y-10">
      {hasPermission('period_read') && <FiscalYearsSection />}
      {hasPermission('fx_revaluation') && <FxRevaluationSection />}
    </div>
  );
};

export default AccountingPeriodsSettings;
