// frontend/src/pages/Settings.jsx - profile, password, organization settings
// and system tools, all against the real API.

import {
  AlertTriangle,
  Building2,
  CalendarRange,
  Database,
  Download,
  Globe,
  Network,
  Save,
  Shield,
  User,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import GovernanceSettings from '../components/Governance/GovernanceSettings';
import AccountingPeriodsSettings from '../components/Settings/AccountingPeriodsSettings';
import TwoFactorSettings from '../components/Security/TwoFactorSettings';
import ErrorMessage from '../components/UI/ErrorMessage';
import LoadingSpinner from '../components/UI/LoadingSpinner';
import { useAuth } from '../contexts/AuthContext';
import { useLanguage } from '../contexts/LanguageContext';
import { useSecurityContext } from '../contexts/SecurityContext';
import {
  downloadBlobResponse,
  useBackupDatabase,
  useOrganizationSettings,
  useSystemHealth,
  useUpdateOrganizationSettings,
  useUpdateUser,
} from '../hooks/useApi/admin';
import { apiService } from '../services/api';

const todayIso = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

// Same rules as utils/validators.validate_password on the server.
const passwordProblems = (password) => {
  const problems = [];
  if (password.length < 8) problems.push('at least 8 characters');
  if (!/[a-z]/.test(password) || !/[A-Z]/.test(password)) problems.push('upper and lower case letters');
  if (!/\d/.test(password)) problems.push('a number');
  if (!/[!@#$%^&*(),.?":{}|<>]/.test(password)) problems.push('a special character');
  return problems;
};

const Field = ({ label, children, hint }) => (
  <div>
    <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">{label}</label>
    {children}
    {hint && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{hint}</p>}
  </div>
);

// ---------------------------------------------------------------- Profile
// PUT /users/:id. The server requires user_update for this, also for your own profile.
const ProfileSettings = () => {
  const { t, language, changeLanguage } = useLanguage();
  const { user, updateUser, hasPermission } = useAuth();
  const canEdit = hasPermission('user_update');
  const saveProfile = useUpdateUser();

  const [formData, setFormData] = useState({
    first_name: user?.first_name || '',
    last_name: user?.last_name || '',
    email: user?.email || '',
    phone: user?.phone || '',
    language: user?.language || language || 'en',
  });

  const set = (field) => (e) => setFormData((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!user?.id) return;
    const data = {
      first_name: formData.first_name.trim(),
      last_name: formData.last_name.trim(),
      email: formData.email.trim(),
      phone: formData.phone.trim(),
      language: formData.language,
    };
    try {
      await saveProfile.mutateAsync({ id: user.id, data });
      updateUser(data); // keep the signed-in user in sync
      if (formData.language !== language) changeLanguage(formData.language);
    } catch {
      // The API layer already reported the error.
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Profile Information')}</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {canEdit
            ? t('Update your personal information.')
            : t('Your role cannot edit user profiles. Ask an administrator to change these details.')}
        </p>
      </div>

      <fieldset disabled={!canEdit || saveProfile.isLoading} className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <Field label={`${t('First Name')} *`}>
          <input type="text" value={formData.first_name} onChange={set('first_name')} className="form-input mt-1" required maxLength={50} />
        </Field>
        <Field label={`${t('Last Name')} *`}>
          <input type="text" value={formData.last_name} onChange={set('last_name')} className="form-input mt-1" required maxLength={50} />
        </Field>
        <Field label={`${t('Email Address')} *`}>
          <input type="email" value={formData.email} onChange={set('email')} className="form-input mt-1" required />
        </Field>
        <Field label={t('Phone Number')}>
          <input type="tel" value={formData.phone} onChange={set('phone')} className="form-input mt-1" placeholder="+1-234-567-8900" maxLength={20} />
        </Field>
        <Field label={t('Preferred Language')}>
          <select value={formData.language} onChange={set('language')} className="form-select mt-1">
            <option value="en">English</option>
            <option value="ar">العربية (Arabic)</option>
          </select>
        </Field>
      </fieldset>

      {canEdit && (
        <div className="flex justify-end">
          <button type="submit" disabled={saveProfile.isLoading} className="btn-primary flex items-center">
            <Save className="h-4 w-4 mr-2" />
            {saveProfile.isLoading ? t('saving...') : t('Save Changes')}
          </button>
        </div>
      )}
    </form>
  );
};

// ---------------------------------------------------------------- Security
// PUT /auth/change-password. On success the server revokes every session,
// so the user is signed out and must log in with the new password.
const SecuritySettings = () => {
  const { t } = useLanguage();
  const { logout } = useAuth();
  const { securitySettings } = useSecurityContext();
  const [passwordData, setPasswordData] = useState({ current_password: '', new_password: '', confirm_password: '' });
  const [loading, setLoading] = useState(false);

  const set = (field) => (e) => setPasswordData((prev) => ({ ...prev, [field]: e.target.value }));

  const handlePasswordChange = async (e) => {
    e.preventDefault();

    if (passwordData.new_password !== passwordData.confirm_password) {
      toast.error(t('Passwords do not match'));
      return;
    }
    const problems = passwordProblems(passwordData.new_password);
    if (problems.length) {
      toast.error(`${t('New password needs')} ${problems.join(', ')}`);
      return;
    }

    setLoading(true);
    try {
      await apiService.auth.changePassword({
        current_password: passwordData.current_password,
        new_password: passwordData.new_password,
      });
      setPasswordData({ current_password: '', new_password: '', confirm_password: '' });
      toast.success(t('Password changed. All sessions were signed out; please log in again with your new password.'), { duration: 6000 });
      await logout('password_changed');
    } catch {
      // The API layer already reported the error (e.g. wrong current password).
      setLoading(false);
    }
  };

  return (
    <div className="space-y-8">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Change Password')}</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {t('After changing your password you will be signed out everywhere and must log in again.')}
        </p>

        <form onSubmit={handlePasswordChange} className="mt-6 space-y-4">
          <Field label={`${t('Current Password')} *`}>
            <input type="password" value={passwordData.current_password} onChange={set('current_password')} className="form-input mt-1" required autoComplete="current-password" />
          </Field>
          <Field
            label={`${t('New Password')} *`}
            hint={t('At least 8 characters with upper and lower case letters, a number and a special character.')}
          >
            <input type="password" value={passwordData.new_password} onChange={set('new_password')} className="form-input mt-1" required minLength={8} autoComplete="new-password" />
          </Field>
          <Field label={`${t('Confirm New Password')} *`}>
            <input type="password" value={passwordData.confirm_password} onChange={set('confirm_password')} className="form-input mt-1" required autoComplete="new-password" />
          </Field>

          <button type="submit" disabled={loading} className="btn-primary flex items-center">
            {loading && <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>}
            {t('Update Password')}
          </button>
        </form>
      </div>

      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Security Information')}</h3>
        <div className="mt-6 bg-gray-50 dark:bg-gray-700 rounded-lg p-4">
          <dl className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Session Timeout')}</dt>
              <dd className="text-sm text-gray-900 dark:text-gray-100">
                {Math.round(securitySettings.sessionTimeout / 60000)} minutes
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Password Policy')}</dt>
              <dd className="text-sm text-gray-900 dark:text-gray-100">
                Min {securitySettings.passwordPolicy.minLength} characters, mixed case, number and special character
              </dd>
            </div>
          </dl>
        </div>
      </div>

      <div className="border-t border-gray-200 pt-8 dark:border-gray-700">
        <TwoFactorSettings />
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- Preferences
const PreferencesSettings = () => {
  const { t, language, changeLanguage } = useLanguage();

  return (
    <div className="space-y-6">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('User Preferences')}</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {t('Interface language for this browser. Light/dark theme is switched from the top bar.')}
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <Field label={t('Language')}>
          <select value={language} onChange={(e) => changeLanguage(e.target.value)} className="form-select mt-1">
            <option value="en">English</option>
            <option value="ar">العربية (Arabic)</option>
          </select>
        </Field>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- Organization
// GET/PUT /organization/settings
const organizationFormFromSettings = (data) => ({
  organization_name: data?.organization_info?.organization_name || '',
  organization_name_ar: data?.organization_info?.organization_name_ar || '',
  address: data?.organization_info?.address || '',
  phone: data?.organization_info?.phone || '',
  email: data?.organization_info?.email || '',
  website: data?.organization_info?.website || '',
  tax_number: data?.organization_info?.tax_number || '',
  base_currency_id: data?.financial_settings?.base_currency?.id ? String(data.financial_settings.base_currency.id) : '',
  fiscal_year_start: data?.financial_settings?.fiscal_year_start || '',
  fiscal_year_end: data?.financial_settings?.fiscal_year_end || '',
  default_language: data?.system_settings?.default_language || 'en',
  date_format: data?.system_settings?.date_format || 'DD/MM/YYYY',
  time_zone: data?.system_settings?.time_zone || 'UTC',
  ...policyFormFromSettings(data?.accounting_policies),
});

// accounting_policies is read nested and written flat with the other fields.
const POLICY_ACCOUNT_FIELDS = [
  ['closing_account_code', 'Closing (net assets) account', 'An equity account; the year-end close posts the surplus or deficit here.'],
  ['fx_gain_account_code', 'FX gain account', 'A revenue account for unrealised exchange gains.'],
  ['fx_loss_account_code', 'FX loss account', 'An expense account for unrealised exchange losses.'],
  ['ap_account_code', 'Accounts payable account', 'A liability account; approved supplier invoices are credited here.'],
  ['advance_account_code', 'Staff advances account', 'An asset account; issued staff advances are debited here.'],
  // Phase 4 (G22): grant accounting
  ['restricted_net_assets_code', 'Restricted net assets account', 'An equity account for donor-restricted net assets.'],
  ['grant_receivable_account_code', 'Grant receivable account', 'An asset account for awarded grant amounts not yet received.'],
  ['grant_revenue_account_code', 'Grant revenue account', 'A revenue account where restricted grant income is recognized.'],
  ['release_restricted_account_code', 'Release from restriction (restricted side)', 'A revenue account debited when restricted funds are released.'],
  ['release_unrestricted_account_code', 'Release from restriction (unrestricted side)', 'A revenue account credited when restricted funds are released.'],
  ['donor_refund_account_code', 'Donor refund payable account', 'A liability account for unspent funds refundable to the donor at close-out.'],
  // Phase 5 (G21): monthly depreciation; per-asset accounts override these
  ['depreciation_expense_account_code', 'Depreciation expense account', 'An expense account debited by monthly depreciation (default 5500).'],
  ['accumulated_depreciation_account_code', 'Accumulated depreciation account', 'An asset (contra) account credited by monthly depreciation (default 1220).'],
];

const BUDGET_CONTROL_MODES = [
  ['off', 'Off - do not check spending against budgets'],
  ['warn', 'Warn - allow overspending with a warning'],
  ['block', 'Block - refuse spending beyond a budget line'],
];

const ATTACHMENT_TYPES = [
  ['journal_entry', 'Journal entries'],
  ['supplier_invoice', 'Supplier invoices'],
  ['voucher', 'Vouchers'],
  ['advance', 'Staff advances'],
  ['purchase_order', 'Purchase orders'],
];

const policyFormFromSettings = (policies) => ({
  journal_approval_threshold:
    policies?.journal_approval_threshold !== undefined && policies?.journal_approval_threshold !== null
      ? String(policies.journal_approval_threshold)
      : '',
  enforce_segregation_of_duties: policies ? !!policies.enforce_segregation_of_duties : true,
  closing_account_code: policies?.closing_account_code || '',
  fx_gain_account_code: policies?.fx_gain_account_code || '',
  fx_loss_account_code: policies?.fx_loss_account_code || '',
  ap_account_code: policies?.ap_account_code || '',
  advance_account_code: policies?.advance_account_code || '',
  restricted_net_assets_code: policies?.restricted_net_assets_code || '',
  grant_receivable_account_code: policies?.grant_receivable_account_code || '',
  grant_revenue_account_code: policies?.grant_revenue_account_code || '',
  release_restricted_account_code: policies?.release_restricted_account_code || '',
  release_unrestricted_account_code: policies?.release_unrestricted_account_code || '',
  donor_refund_account_code: policies?.donor_refund_account_code || '',
  depreciation_expense_account_code: policies?.depreciation_expense_account_code || '',
  accumulated_depreciation_account_code: policies?.accumulated_depreciation_account_code || '',
  auto_post_depreciation: policies ? !!policies.auto_post_depreciation : false,
  // Phase 4 (G24): three-way match. Empty threshold = invoices never need a PO.
  invoice_po_required_threshold:
    policies?.invoice_po_required_threshold !== undefined && policies?.invoice_po_required_threshold !== null
      ? String(policies.invoice_po_required_threshold)
      : '',
  match_tolerance_pct:
    policies?.match_tolerance_pct !== undefined && policies?.match_tolerance_pct !== null
      ? String(policies.match_tolerance_pct)
      : '0',
  budget_control_mode: policies?.budget_control_mode || 'warn',
  attachment_required_types: Array.isArray(policies?.attachment_required_types)
    ? policies.attachment_required_types
    : String(policies?.attachment_required_types || '').split(',').filter(Boolean),
  attachment_required_threshold:
    policies?.attachment_required_threshold !== undefined && policies?.attachment_required_threshold !== null
      ? String(policies.attachment_required_threshold)
      : '',
});

const OrganizationSettings = () => {
  const { t, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canUpdate = hasPermission('organization_update');
  const settingsQuery = useOrganizationSettings();
  const saveSettings = useUpdateOrganizationSettings();
  const [form, setForm] = useState(() => organizationFormFromSettings(null));

  useEffect(() => {
    if (settingsQuery.data) setForm(organizationFormFromSettings(settingsQuery.data));
  }, [settingsQuery.data]);

  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const options = settingsQuery.data?.available_options || {};

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.organization_name.trim()) {
      toast.error(t('Organization name cannot be empty'));
      return;
    }
    if (form.fiscal_year_start && form.fiscal_year_end && form.fiscal_year_end <= form.fiscal_year_start) {
      toast.error(t('Fiscal year end must be after fiscal year start'));
      return;
    }
    const threshold = form.journal_approval_threshold.trim();
    if (threshold && (Number.isNaN(Number(threshold)) || Number(threshold) < 0)) {
      toast.error(t('The approval threshold must be a number of 0 or more'));
      return;
    }
    const attachmentThreshold = String(form.attachment_required_threshold).trim();
    if (attachmentThreshold && (Number.isNaN(Number(attachmentThreshold)) || Number(attachmentThreshold) < 0)) {
      toast.error(t('The attachment threshold must be a number of 0 or more'));
      return;
    }
    const poThreshold = String(form.invoice_po_required_threshold).trim();
    if (poThreshold && (Number.isNaN(Number(poThreshold)) || Number(poThreshold) < 0)) {
      toast.error(t('The purchase order threshold must be a number of 0 or more'));
      return;
    }
    const tolerance = String(form.match_tolerance_pct).trim();
    if (tolerance && (Number.isNaN(Number(tolerance)) || Number(tolerance) < 0 || Number(tolerance) > 100)) {
      toast.error(t('The match tolerance must be between 0 and 100'));
      return;
    }
    const {
      base_currency_id, fiscal_year_start, fiscal_year_end,
      journal_approval_threshold, enforce_segregation_of_duties,
      closing_account_code, fx_gain_account_code, fx_loss_account_code,
      ap_account_code, advance_account_code,
      budget_control_mode, attachment_required_types, attachment_required_threshold,
      invoice_po_required_threshold, match_tolerance_pct,
      ...rest
    } = form;
    // Account codes are added below only when filled in.
    POLICY_ACCOUNT_FIELDS.forEach(([field]) => delete rest[field]);
    const payload = {
      ...rest,
      enforce_segregation_of_duties,
      budget_control_mode,
      attachment_required_types,
      auto_post_depreciation: !!form.auto_post_depreciation,
    };
    if (attachmentThreshold) payload.attachment_required_threshold = Number(attachmentThreshold);
    if (threshold) payload.journal_approval_threshold = Number(threshold);
    payload.invoice_po_required_threshold = poThreshold ? Number(poThreshold) : null;
    payload.match_tolerance_pct = tolerance ? Number(tolerance) : 0;
    // The server rejects an empty account code, so only send filled-in ones.
    POLICY_ACCOUNT_FIELDS.forEach(([field]) => {
      const code = form[field].trim();
      if (code) payload[field] = code;
    });
    if (base_currency_id) payload.base_currency_id = Number(base_currency_id);
    // The server ignores empty fiscal dates, so only send set ones.
    if (fiscal_year_start) payload.fiscal_year_start = fiscal_year_start;
    if (fiscal_year_end) payload.fiscal_year_end = fiscal_year_end;
    try {
      await saveSettings.mutateAsync(payload);
    } catch {
      // The API layer already reported the error.
    }
  };

  if (settingsQuery.isLoading) {
    return <div className="py-8 flex justify-center"><LoadingSpinner size="md" message={t('loading')} /></div>;
  }
  if (settingsQuery.isError) {
    return (
      <ErrorMessage
        message={settingsQuery.error?.response?.data?.message || t('Failed to load organization settings')}
        onRetry={() => settingsQuery.refetch()}
      />
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-8">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Organization')}</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {canUpdate ? t('Organization details, base currency, fiscal year and accounting policies.') : t('You can view these settings; changing them needs the organization_update permission.')}
          {settingsQuery.data?.metadata?.updated_at && ` ${t('Last updated')}: ${formatDate(settingsQuery.data.metadata.updated_at)}`}
        </p>
      </div>

      <fieldset disabled={!canUpdate || saveSettings.isLoading} className="space-y-8">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <Field label={`${t('Organization Name')} *`}>
            <input type="text" value={form.organization_name} onChange={set('organization_name')} className="form-input mt-1" required />
          </Field>
          <Field label={t('Organization Name (Arabic)')}>
            <input type="text" dir="rtl" value={form.organization_name_ar} onChange={set('organization_name_ar')} className="form-input mt-1" />
          </Field>
          <Field label={t('Email')}>
            <input type="email" value={form.email} onChange={set('email')} className="form-input mt-1" />
          </Field>
          <Field label={t('Phone')}>
            <input type="tel" value={form.phone} onChange={set('phone')} className="form-input mt-1" maxLength={20} />
          </Field>
          <Field label={t('Website')}>
            <input type="text" value={form.website} onChange={set('website')} className="form-input mt-1" placeholder="https://" />
          </Field>
          <Field label={t('Tax Number')}>
            <input type="text" value={form.tax_number} onChange={set('tax_number')} className="form-input mt-1" />
          </Field>
          <div className="md:col-span-2">
            <Field label={t('Address')}>
              <textarea value={form.address} onChange={set('address')} className="form-input mt-1" rows={2} />
            </Field>
          </div>
        </div>

        <div>
          <h4 className="text-md font-medium text-gray-900 dark:text-white mb-4">{t('Financial Settings')}</h4>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <Field label={t('Base Currency')} hint={t('Changing the base currency affects how amounts are reported.')}>
              <select value={form.base_currency_id} onChange={set('base_currency_id')} className="form-select mt-1">
                <option value="">{t('Select currency')}</option>
                {(options.currencies || []).map((c) => (
                  <option key={c.id} value={String(c.id)}>{c.code} - {c.name}</option>
                ))}
              </select>
            </Field>
            <Field label={t('Fiscal Year Start')}>
              <input type="date" value={form.fiscal_year_start} onChange={set('fiscal_year_start')} className="form-input mt-1" />
            </Field>
            <Field label={t('Fiscal Year End')}>
              <input type="date" value={form.fiscal_year_end} onChange={set('fiscal_year_end')} className="form-input mt-1" />
            </Field>
          </div>
        </div>

        <div>
          <h4 className="text-md font-medium text-gray-900 dark:text-white mb-4">{t('Accounting Policies')}</h4>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <Field
              label={t('Journal approval threshold')}
              hint={t('Entries with a base-currency total above this amount must be approved before posting. 0 means every entry needs approval.')}
            >
              <input
                type="number"
                min="0"
                step="0.01"
                value={form.journal_approval_threshold}
                onChange={set('journal_approval_threshold')}
                className="form-input mt-1"
              />
            </Field>
            {POLICY_ACCOUNT_FIELDS.map(([field, label, hint]) => (
              <Field key={field} label={t(label)} hint={t(hint)}>
                <input type="text" value={form[field]} onChange={set(field)} className="form-input mt-1" placeholder={t('Account code')} />
              </Field>
            ))}
            <Field
              label={t('Budget control')}
              hint={t('How spending tagged with a budget line is checked against what is still available.')}
            >
              <select value={form.budget_control_mode} onChange={set('budget_control_mode')} className="form-select mt-1">
                {BUDGET_CONTROL_MODES.map(([value, label]) => (
                  <option key={value} value={value}>{t(label)}</option>
                ))}
              </select>
            </Field>
            <Field
              label={t('Invoices need a purchase order from')}
              hint={t('Supplier invoices with a base-currency total of at least this need a purchase order and goods receipt (three-way match). Empty = off.')}
            >
              <input
                type="number"
                min="0"
                step="0.01"
                value={form.invoice_po_required_threshold}
                onChange={set('invoice_po_required_threshold')}
                className="form-input mt-1"
              />
            </Field>
            <Field
              label={t('Match tolerance (%)')}
              hint={t('How far an invoice price may exceed the purchase order price before approval is refused.')}
            >
              <input
                type="number"
                min="0"
                max="100"
                step="0.01"
                value={form.match_tolerance_pct}
                onChange={set('match_tolerance_pct')}
                className="form-input mt-1"
              />
            </Field>
            <Field
              label={t('Attachment threshold')}
              hint={t('Documents of the selected types with a base-currency amount of at least this need a supporting document before approval. 0 = always.')}
            >
              <input
                type="number"
                min="0"
                step="0.01"
                value={form.attachment_required_threshold}
                onChange={set('attachment_required_threshold')}
                className="form-input mt-1"
              />
            </Field>
            <div>
              <span className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {t('Supporting document required for')}
              </span>
              <div className="mt-1 space-y-1">
                {ATTACHMENT_TYPES.map(([value, label]) => (
                  <label key={value} className="flex items-center text-sm text-gray-700 dark:text-gray-300">
                    <input
                      type="checkbox"
                      className="form-checkbox mr-2"
                      checked={form.attachment_required_types.includes(value)}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          attachment_required_types: e.target.checked
                            ? [...prev.attachment_required_types, value]
                            : prev.attachment_required_types.filter((type) => type !== value),
                        }))
                      }
                    />
                    {t(label)}
                  </label>
                ))}
              </div>
            </div>
            <div className="md:col-span-3">
              <label className="flex items-center text-sm text-gray-700 dark:text-gray-300">
                <input
                  type="checkbox"
                  className="form-checkbox mr-2"
                  checked={form.enforce_segregation_of_duties}
                  onChange={(e) => setForm((prev) => ({ ...prev, enforce_segregation_of_duties: e.target.checked }))}
                />
                {t('Enforce segregation of duties (the preparer of an entry cannot approve or post it)')}
              </label>
              <label className="mt-2 flex items-center text-sm text-gray-700 dark:text-gray-300">
                <input
                  type="checkbox"
                  className="form-checkbox mr-2"
                  checked={form.auto_post_depreciation}
                  onChange={(e) => setForm((prev) => ({ ...prev, auto_post_depreciation: e.target.checked }))}
                />
                {t('Post monthly depreciation automatically (otherwise it waits for approval)')}
              </label>
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                {t('Depreciation for the previous month is charged automatically on the 1st of each month.')}
              </p>
              {!form.enforce_segregation_of_duties && (
                <p className="mt-2 text-sm text-yellow-700 dark:text-yellow-400 flex items-start">
                  <AlertTriangle className="h-4 w-4 mr-1 mt-0.5 flex-shrink-0" />
                  {t('Segregation of duties is off: one person can prepare, approve and post the same entry. Auditors and donors usually expect this control to be on.')}
                </p>
              )}
            </div>
          </div>
        </div>

        <div>
          <h4 className="text-md font-medium text-gray-900 dark:text-white mb-4">{t('System Settings')}</h4>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <Field label={t('Default Language')}>
              <select value={form.default_language} onChange={set('default_language')} className="form-select mt-1">
                {(options.languages || []).map((o) => <option key={o.code} value={o.code}>{o.name}</option>)}
              </select>
            </Field>
            <Field label={t('Date Format')}>
              <select value={form.date_format} onChange={set('date_format')} className="form-select mt-1">
                {(options.date_formats || []).map((o) => <option key={o.code} value={o.code}>{o.name}</option>)}
              </select>
            </Field>
            <Field label={t('Time Zone')}>
              <select value={form.time_zone} onChange={set('time_zone')} className="form-select mt-1">
                {(options.time_zones || []).map((o) => <option key={o.code} value={o.code}>{o.name}</option>)}
              </select>
            </Field>
          </div>
        </div>
      </fieldset>

      {canUpdate && (
        <div className="flex justify-end">
          <button type="submit" disabled={saveSettings.isLoading} className="btn-primary flex items-center">
            <Save className="h-4 w-4 mr-2" />
            {saveSettings.isLoading ? t('saving...') : t('Save Organization Settings')}
          </button>
        </div>
      )}
    </form>
  );
};

// ---------------------------------------------------------------- System
const HEALTH_COLORS = {
  healthy: 'text-green-600 dark:text-green-400',
  warning: 'text-yellow-600 dark:text-yellow-400',
  critical: 'text-red-600 dark:text-red-400',
  unhealthy: 'text-red-600 dark:text-red-400',
};

const SystemSettings = () => {
  const { t, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const isSystemAdmin = hasPermission('system_admin');
  const canExport = hasPermission('reports_read');

  const healthQuery = useSystemHealth({ enabled: isSystemAdmin });
  const backup = useBackupDatabase();

  const [tbDate, setTbDate] = useState(todayIso());
  const [tbFormat, setTbFormat] = useState('excel');
  const [fsStart, setFsStart] = useState(`${todayIso().slice(0, 4)}-01-01`);
  const [fsEnd, setFsEnd] = useState(todayIso());
  const [exporting, setExporting] = useState(null);

  const exportTrialBalance = async () => {
    setExporting('tb');
    try {
      const response = await apiService.dataExchange.exportTrialBalance({ as_of_date: tbDate, format: tbFormat });
      downloadBlobResponse(response, `trial_balance_${tbDate.replace(/-/g, '')}.${tbFormat === 'excel' ? 'xlsx' : 'csv'}`);
      toast.success(t('Trial balance exported'));
    } catch {
      // The API layer already reported the error.
    } finally {
      setExporting(null);
    }
  };

  const exportFinancialStatements = async () => {
    if (fsStart > fsEnd) {
      toast.error(t('Start date must be on or before end date'));
      return;
    }
    setExporting('fs');
    try {
      const response = await apiService.dataExchange.exportFinancialStatements({ start_date: fsStart, end_date: fsEnd, format: 'excel' });
      downloadBlobResponse(response, `financial_statements_${fsStart.replace(/-/g, '')}_${fsEnd.replace(/-/g, '')}.xlsx`);
      toast.success(t('Financial statements exported'));
    } catch {
      // The API layer already reported the error.
    } finally {
      setExporting(null);
    }
  };

  const health = healthQuery.data;
  const checks = health?.health_checks;

  return (
    <div className="space-y-8">
      {isSystemAdmin && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('System Health')}</h3>
              {health?.checked_at && (
                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                  {t('Checked')}: {formatDate(health.checked_at)} {new Date(health.checked_at).toLocaleTimeString()}
                </p>
              )}
            </div>
            <button type="button" onClick={() => healthQuery.refetch()} disabled={healthQuery.isFetching} className="btn-secondary">
              {healthQuery.isFetching ? t('Checking...') : t('Refresh')}
            </button>
          </div>

          {healthQuery.isLoading ? (
            <LoadingSpinner size="sm" message={t('loading')} />
          ) : healthQuery.isError ? (
            <ErrorMessage message={t('Failed to load system health')} onRetry={() => healthQuery.refetch()} />
          ) : checks ? (
            <div className="bg-gray-50 dark:bg-gray-700 rounded-lg p-4">
              <dl className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Overall Status')}</dt>
                  <dd className={`text-sm capitalize ${HEALTH_COLORS[health.overall_status] || ''}`}>{health.overall_status}</dd>
                </div>
                <div>
                  <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Version')}</dt>
                  <dd className="text-sm text-gray-900 dark:text-gray-100">{checks.application?.version || '-'}</dd>
                </div>
                <div>
                  <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Database')}</dt>
                  <dd className={`text-sm capitalize ${HEALTH_COLORS[checks.database?.status] || ''}`}>
                    {checks.database?.status}
                    {checks.database?.status === 'healthy' && ` (${checks.database.total_tables} tables)`}
                  </dd>
                </div>
                <div>
                  <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Disk')}</dt>
                  <dd className={`text-sm ${HEALTH_COLORS[checks.storage?.status] || ''}`}>
                    {checks.storage?.disk_free_gb} GB free of {checks.storage?.disk_total_gb} GB ({checks.storage?.disk_used_percent}% used)
                  </dd>
                </div>
              </dl>
            </div>
          ) : null}

          <div>
            <button type="button" onClick={() => backup.mutate()} disabled={backup.isLoading} className="btn-secondary w-full flex items-center justify-center">
              <Database className="h-4 w-4 mr-2" />
              {backup.isLoading ? t('backing up...') : t('Backup Database')}
            </button>
            {backup.data?.data?.timestamp && (
              <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
                {t('Last backup from this page')}: {formatDate(backup.data.data.timestamp)} {new Date(backup.data.data.timestamp).toLocaleTimeString()}
              </p>
            )}
          </div>
        </div>
      )}

      {canExport && (
        <div className="space-y-6">
          <div>
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Export Data')}</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">{t('Download accounting data as files.')}</p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <Field label={t('Trial Balance as of')}>
              <input type="date" value={tbDate} onChange={(e) => setTbDate(e.target.value)} className="form-input mt-1" />
            </Field>
            <Field label={t('Format')}>
              <select value={tbFormat} onChange={(e) => setTbFormat(e.target.value)} className="form-select mt-1">
                <option value="excel">Excel (.xlsx)</option>
                <option value="csv">CSV</option>
              </select>
            </Field>
            <button type="button" onClick={exportTrialBalance} disabled={!!exporting || !tbDate} className="btn-secondary flex items-center justify-center">
              <Download className="h-4 w-4 mr-2" />
              {exporting === 'tb' ? t('exporting...') : t('Export Trial Balance')}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <Field label={t('Financial Statements from')}>
              <input type="date" value={fsStart} onChange={(e) => setFsStart(e.target.value)} className="form-input mt-1" />
            </Field>
            <Field label={t('to')}>
              <input type="date" value={fsEnd} onChange={(e) => setFsEnd(e.target.value)} className="form-input mt-1" />
            </Field>
            <button type="button" onClick={exportFinancialStatements} disabled={!!exporting || !fsStart || !fsEnd} className="btn-secondary flex items-center justify-center">
              <Download className="h-4 w-4 mr-2" />
              {exporting === 'fs' ? t('exporting...') : t('Export Financial Statements (Excel)')}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

const TAB_COMPONENTS = {
  profile: ProfileSettings,
  security: SecuritySettings,
  preferences: PreferencesSettings,
  organization: OrganizationSettings,
  periods: AccountingPeriodsSettings,
  governance: GovernanceSettings,
  system: SystemSettings,
};

const Settings = () => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const [activeTab, setActiveTab] = useState('profile');

  const tabs = [
    { id: 'profile', name: t('Profile'), icon: User },
    { id: 'security', name: t('Security'), icon: Shield },
    { id: 'preferences', name: t('Preferences'), icon: Globe },
    hasPermission('organization_read') && { id: 'organization', name: t('Organization'), icon: Building2 },
    (hasPermission('period_read') || hasPermission('fx_revaluation')) && { id: 'periods', name: t('Accounting Periods'), icon: CalendarRange },
    (hasPermission('org_unit_read') || hasPermission('approval_rule_read') || hasPermission('delegation_manage')) && { id: 'governance', name: t('Governance'), icon: Network },
    (hasPermission('system_admin') || hasPermission('reports_read')) && { id: 'system', name: t('System'), icon: Database },
  ].filter(Boolean);

  const current = tabs.some((tab) => tab.id === activeTab) ? activeTab : 'profile';
  const TabContent = TAB_COMPONENTS[current];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl">{t('settings')}</h2>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">{t('Manage your account settings and preferences')}</p>
      </div>

      <div className="bg-white dark:bg-gray-800 shadow rounded-lg">
        <div className="border-b border-gray-200 dark:border-gray-700">
          <nav className="-mb-px flex space-x-8 px-6 overflow-x-auto">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id)}
                  className={`
                    py-4 px-1 border-b-2 font-medium text-sm flex items-center space-x-2 transition-colors duration-200
                    ${current === tab.id
                      ? 'border-indigo-500 text-indigo-600 dark:text-indigo-400'
                      : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400 dark:hover:text-gray-300'
                    }
                  `}
                >
                  <Icon className="h-4 w-4" />
                  <span>{tab.name}</span>
                </button>
              );
            })}
          </nav>
        </div>

        <div className="p-6">
          <TabContent />
        </div>
      </div>
    </div>
  );
};

export default Settings;
