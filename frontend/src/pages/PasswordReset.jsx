// frontend/src/pages/PasswordReset.jsx - "forgot password" and the page the
// reset e-mail links to (Phase 7).
//   /forgot-password          POST /auth/forgot-password { email }. The answer
//                             is the same whether or not the address exists.
//   /reset-password?token=... POST /auth/reset-password { token, new_password }.
//                             The token is taken out of the address bar at once
//                             so it is not kept in the browser history.
import { ArrowLeft, Loader, MailCheck } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import toast from 'react-hot-toast';
import PasswordRules, { passwordMeetsRules } from '../components/Security/PasswordRules';
import { useLanguage } from '../contexts/LanguageContext';
import { useAuth } from '../hooks/useAuth';

const INPUT_CLASS =
  'mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm text-gray-900 placeholder-gray-500 focus:border-indigo-500 focus:outline-none focus:ring-indigo-500 dark:border-gray-600 dark:bg-gray-700 dark:text-white dark:placeholder-gray-400';
const BUTTON_CLASS =
  'inline-flex w-full items-center justify-center gap-2 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50';

const Shell = ({ title, subtitle, children }) => (
  <div className="flex min-h-screen items-center justify-center bg-gray-50 px-4 py-12 dark:bg-gray-900 sm:px-6 lg:px-8">
    <div className="w-full max-w-md space-y-8">
      <div>
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-indigo-600">
          <span className="text-xl font-bold text-white">N</span>
        </div>
        <h2 className="mt-6 text-center text-3xl font-extrabold text-gray-900 dark:text-white">{title}</h2>
        {subtitle && <p className="mt-2 text-center text-sm text-gray-600 dark:text-gray-400">{subtitle}</p>}
      </div>
      {children}
    </div>
  </div>
);

const BackToSignIn = () => {
  const { t } = useLanguage();
  return (
    <Link
      to="/login"
      className="inline-flex w-full items-center justify-center gap-2 text-sm text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-200"
    >
      <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
      {t('Back to sign in')}
    </Link>
  );
};

const ErrorBox = ({ message }) =>
  message ? (
    <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300">
      {message}
    </div>
  ) : null;

export const ForgotPasswordPage = () => {
  const { t } = useLanguage();
  const { requestPasswordReset, isAuthenticated } = useAuth();
  const [email, setEmail] = useState('');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState(null);

  if (isAuthenticated) return <Navigate to="/" replace />;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!email.trim()) return;
    setSending(true);
    setError(null);
    try {
      await requestPasswordReset(email.trim());
      setSent(true);
    } catch (err) {
      setError(t(err.message || 'Failed to request password reset'));
    } finally {
      setSending(false);
    }
  };

  return (
    <Shell title={t('Reset your password')} subtitle={!sent && t('Enter the e-mail address of your account.')}>
      {sent ? (
        <div className="space-y-6">
          <div className="flex items-start gap-3 rounded-md border border-green-200 bg-green-50 p-4 text-sm text-green-800 dark:border-green-800 dark:bg-green-900/20 dark:text-green-300">
            <MailCheck className="h-5 w-5 flex-shrink-0" />
            <p>{t('If an account uses this address, a reset link is on its way. The link works once, for 60 minutes.')}</p>
          </div>
          <BackToSignIn />
        </div>
      ) : (
        <form className="space-y-6" onSubmit={handleSubmit}>
          <ErrorBox message={error} />
          <div>
            <label htmlFor="reset-email" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              {t('Email')}
            </label>
            <input id="reset-email" type="email" dir="ltr" autoComplete="email" required autoFocus
              className={INPUT_CLASS} value={email} onChange={(e) => setEmail(e.target.value)} disabled={sending} />
          </div>
          <button type="submit" className={BUTTON_CLASS} disabled={sending || !email.trim()}>
            {sending && <Loader className="h-4 w-4 animate-spin" />}
            {t('Send reset link')}
          </button>
          <BackToSignIn />
        </form>
      )}
    </Shell>
  );
};

// Read once, before the first render removes it from the address bar.
const tokenFromLocation = () => new URLSearchParams(window.location.search).get('token') || '';

export const ResetPasswordPage = () => {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const { resetPassword, isAuthenticated } = useAuth();
  const [token] = useState(tokenFromLocation);
  const [form, setForm] = useState({ next: '', confirm: '' });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (window.location.search) {
      window.history.replaceState(null, '', window.location.pathname);
    }
  }, []);

  if (isAuthenticated) return <Navigate to="/" replace />;

  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const mismatch = form.confirm.length > 0 && form.next !== form.confirm;
  const canSubmit = token && passwordMeetsRules(form.next) && form.next === form.confirm && !saving;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!canSubmit) return;
    setSaving(true);
    setError(null);
    try {
      await resetPassword({ token, password: form.next });
      toast.success(t('Password changed. Sign in with your new password.'));
      navigate('/login', { replace: true });
    } catch (err) {
      setError(t(err.message || 'Failed to reset password'));
    } finally {
      setSaving(false);
    }
  };

  if (!token) {
    return (
      <Shell title={t('Reset your password')}>
        <div className="space-y-6">
          <ErrorBox message={t('This reset link is not valid. Ask for a new one.')} />
          <Link to="/forgot-password" className={BUTTON_CLASS}>
            {t('Ask for a new link')}
          </Link>
          <BackToSignIn />
        </div>
      </Shell>
    );
  }

  return (
    <Shell title={t('Choose a new password')} subtitle={t('Every open session is signed out when the password changes.')}>
      <form className="space-y-6" onSubmit={handleSubmit}>
        <ErrorBox message={error} />
        <div>
          <label htmlFor="reset-new-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            {t('New password')}
          </label>
          <input id="reset-new-password" type="password" autoComplete="new-password" required autoFocus
            className={INPUT_CLASS} value={form.next} onChange={set('next')} disabled={saving} />
          <PasswordRules password={form.next} />
        </div>
        <div>
          <label htmlFor="reset-confirm-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            {t('Confirm new password')}
          </label>
          <input id="reset-confirm-password" type="password" autoComplete="new-password" required
            className={INPUT_CLASS} value={form.confirm} onChange={set('confirm')} disabled={saving} />
          {mismatch && (
            <p className="mt-1 text-xs text-red-600 dark:text-red-400">{t('The passwords do not match')}</p>
          )}
        </div>
        <button type="submit" className={BUTTON_CLASS} disabled={!canSubmit}>
          {saving && <Loader className="h-4 w-4 animate-spin" />}
          {t('Change password')}
        </button>
        <BackToSignIn />
      </form>
    </Shell>
  );
};
