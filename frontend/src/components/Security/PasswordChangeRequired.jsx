// frontend/src/components/Security/PasswordChangeRequired.jsx - mandatory
// password change (Phase 7). Shown instead of the app when the password was
// set by an administrator (a new account or a reset): login / me carry
// password_change_required, and every other request answers 403
// { code: 'password_change_required' } until the user picks their own.
// Changing the password ends every session, so the user then signs in again.
import { KeyRound, Loader, LogOut } from 'lucide-react';
import { useState } from 'react';
import toast from 'react-hot-toast';
import { useAuth } from '../../contexts/AuthContext';
import { useLanguage } from '../../contexts/LanguageContext';
import PasswordRules, { passwordMeetsRules } from './PasswordRules';

const INPUT_CLASS =
  'mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm text-gray-900 focus:border-indigo-500 focus:outline-hidden focus:ring-indigo-500 dark:border-gray-600 dark:bg-gray-700 dark:text-white';

const PasswordChangeRequired = () => {
  const { t } = useLanguage();
  const { user, logout, changePassword, endSessionLocally } = useAuth();
  const [form, setForm] = useState({ current: '', next: '', confirm: '' });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const mismatch = form.confirm.length > 0 && form.next !== form.confirm;
  const canSubmit =
    form.current && passwordMeetsRules(form.next) && form.next === form.confirm && !saving;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!canSubmit) return;
    setSaving(true);
    setError(null);
    try {
      await changePassword({ currentPassword: form.current, newPassword: form.next });
      toast.success(t('Password changed. Sign in with your new password.'));
      endSessionLocally();
    } catch (err) {
      setError(t(err.message || 'Failed to change password'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="min-h-screen bg-gray-50 px-4 py-12 dark:bg-gray-900">
      <div className="mx-auto max-w-md rounded-lg bg-white p-6 shadow-sm dark:bg-gray-800">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-yellow-100 p-2 dark:bg-yellow-900/30">
            <KeyRound className="h-6 w-6 text-yellow-700 dark:text-yellow-400" />
          </div>
          <div className="min-w-0 flex-1">
            <h1 className="text-xl font-semibold text-gray-900 dark:text-white">
              {t('Change your password')}
            </h1>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t('Your password was set by an administrator. Choose your own password to continue.')}
            </p>
            {user?.username && (
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                {t('Signed in as')} <span dir="ltr">{user.username}</span>
              </p>
            )}
          </div>
        </div>

        <form className="mt-6 space-y-4" onSubmit={handleSubmit}>
          {error && (
            <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300">
              {error}
            </div>
          )}
          <div>
            <label htmlFor="current-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              {t('Temporary password')}
            </label>
            <input id="current-password" type="password" autoComplete="current-password" required
              className={INPUT_CLASS} value={form.current} onChange={set('current')} disabled={saving} />
          </div>
          <div>
            <label htmlFor="new-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              {t('New password')}
            </label>
            <input id="new-password" type="password" autoComplete="new-password" required
              className={INPUT_CLASS} value={form.next} onChange={set('next')} disabled={saving} />
            <PasswordRules password={form.next} />
          </div>
          <div>
            <label htmlFor="confirm-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              {t('Confirm new password')}
            </label>
            <input id="confirm-password" type="password" autoComplete="new-password" required
              className={INPUT_CLASS} value={form.confirm} onChange={set('confirm')} disabled={saving} />
            {mismatch && (
              <p className="mt-1 text-xs text-red-600 dark:text-red-400">{t('The passwords do not match')}</p>
            )}
          </div>
          <button
            type="submit"
            disabled={!canSubmit}
            className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {saving && <Loader className="h-4 w-4 animate-spin" />}
            {t('Change password')}
          </button>
        </form>

        <div className="mt-6 border-t border-gray-200 pt-4 dark:border-gray-700">
          <button
            type="button"
            onClick={() => logout()}
            className="inline-flex items-center gap-2 text-sm text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-200"
          >
            <LogOut className="h-4 w-4" />
            {t('Sign out')}
          </button>
        </div>
      </div>
    </div>
  );
};

export default PasswordChangeRequired;
