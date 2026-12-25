// frontend/src/pages/Login.jsx - password step, then (when 2FA is on) the
// code step: POST /auth/login -> { requires_2fa, mfa_token } ->
// POST /auth/login/2fa { mfa_token, code | recovery_code }. The session
// itself is set by the server in httpOnly cookies.
import { ArrowLeft, Eye, EyeOff, Loader, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import toast from 'react-hot-toast';
import { Navigate } from 'react-router-dom';
import { cleanRecoveryCode, cleanTotpCode } from '../components/Security/TwoFactorEnrollment';
import { useLanguage } from '../contexts/LanguageContext';
import { useAuth } from '../hooks/useAuth';

const INPUT_CLASS =
  'appearance-none relative block w-full px-3 py-2 border border-gray-300 dark:border-gray-600 placeholder-gray-500 dark:placeholder-gray-400 text-gray-900 dark:text-white dark:bg-gray-700 rounded-md focus:outline-none focus:ring-indigo-500 focus:border-indigo-500 focus:z-10 sm:text-sm';

const LoginPage = () => {
  const [credentials, setCredentials] = useState({
    username: '',
    password: '',
  });
  const [loading, setLoading] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [formError, setFormError] = useState(null);

  // 2FA step
  const [challenge, setChallenge] = useState(null); // { mfaToken, expiresIn }
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState('');

  const { login, loginTwoFactor, isAuthenticated } = useAuth();
  const { t } = useLanguage();

  // Redirect if already authenticated
  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  const describeError = (error, fallback) => {
    const status = error?.response?.status;
    const message = error?.response?.data?.message;
    if (status === 429) {
      return message || t('Too many failed attempts. Please try again later.');
    }
    if (!error?.response) return t('Network error. Please check your connection.');
    return message ? t(message) : fallback;
  };

  const backToPassword = () => {
    setChallenge(null);
    setCode('');
    setUseRecovery(false);
    setFormError(null);
    setCredentials((prev) => ({ ...prev, password: '' }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError(null);

    if (!credentials.username || !credentials.password) {
      toast.error(t('Please fill in all fields'));
      return;
    }

    setLoading(true);
    try {
      const result = await login(credentials);
      if (result.requires2fa) {
        setChallenge({ mfaToken: result.mfaToken, expiresIn: result.expiresIn });
        setCode('');
        setUseRecovery(false);
        return;
      }
      toast.success(t('Login successful'));
    } catch (error) {
      setFormError(describeError(error, t('Login failed')));
    } finally {
      setLoading(false);
    }
  };

  const handleCodeSubmit = async (e) => {
    e.preventDefault();
    setFormError(null);
    if (!challenge) return;
    if (useRecovery ? code.length < 10 : code.length !== 6) return;

    setLoading(true);
    try {
      await loginTwoFactor(
        useRecovery
          ? { mfa_token: challenge.mfaToken, recovery_code: code }
          : { mfa_token: challenge.mfaToken, code }
      );
      toast.success(t('Login successful'));
    } catch (error) {
      const data = error?.response?.data;
      if (data?.code === 'mfa_token_invalid') {
        // The challenge expired (5 minutes): start again with the password.
        backToPassword();
        setFormError(t('Your sign-in attempt expired. Please sign in again.'));
        return;
      }
      setCode('');
      setFormError(
        error?.response?.status === 401
          ? t('Invalid 2FA code')
          : describeError(error, t('Login failed'))
      );
    } finally {
      setLoading(false);
    }
  };

  const handleChange = (field) => (e) => {
    setCredentials((prev) => ({
      ...prev,
      [field]: e.target.value,
    }));
  };

  const errorBox = formError && (
    <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300">
      {formError}
    </div>
  );

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-50 dark:bg-gray-900 py-12 px-4 sm:px-6 lg:px-8">
      <div className="max-w-md w-full space-y-8">
        <div>
          <div className="mx-auto h-12 w-12 bg-indigo-600 rounded-full flex items-center justify-center">
            <span className="text-white font-bold text-xl">N</span>
          </div>
          <h2 className="mt-6 text-center text-3xl font-extrabold text-gray-900 dark:text-white">
            NGO Accounting System
          </h2>
          <p className="mt-2 text-center text-sm text-gray-600 dark:text-gray-400">
            {challenge ? t('Two-factor authentication') : t('Sign in to your account')}
          </p>
        </div>

        {challenge ? (
          <form className="mt-8 space-y-6" onSubmit={handleCodeSubmit}>
            <div className="flex items-start gap-3 text-sm text-gray-700 dark:text-gray-300">
              <ShieldCheck className="h-5 w-5 flex-shrink-0 text-indigo-600 dark:text-indigo-400" />
              <p>
                {useRecovery
                  ? t('Enter one of your recovery codes. Each code works only once.')
                  : t('Enter the 6-digit code from your authenticator app.')}
              </p>
            </div>

            {errorBox}

            <div>
              <label htmlFor="mfa-code" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {useRecovery ? t('Recovery code') : t('Authentication code')}
              </label>
              <input
                id="mfa-code"
                name="mfa-code"
                dir="ltr"
                type="text"
                inputMode={useRecovery ? 'text' : 'numeric'}
                autoComplete="one-time-code"
                required
                autoFocus
                className={`mt-1 ${INPUT_CLASS} text-center font-mono tracking-widest`}
                placeholder={useRecovery ? 'XXXXX-XXXXX' : '123456'}
                value={code}
                onChange={(e) =>
                  setCode(useRecovery ? cleanRecoveryCode(e.target.value) : cleanTotpCode(e.target.value))
                }
                disabled={loading}
              />
              <button
                type="button"
                className="mt-2 text-sm text-indigo-600 hover:underline dark:text-indigo-400"
                onClick={() => {
                  setUseRecovery((prev) => !prev);
                  setCode('');
                  setFormError(null);
                }}
                disabled={loading}
              >
                {useRecovery ? t('Use a code from the authenticator app') : t('Use a recovery code instead')}
              </button>
            </div>

            <div className="space-y-3">
              <button
                type="submit"
                disabled={loading || (useRecovery ? code.length < 10 : code.length !== 6)}
                className="group relative w-full flex justify-center items-center gap-2 py-2 px-4 border border-transparent text-sm font-medium rounded-md text-white bg-indigo-600 hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {loading && <Loader className="h-4 w-4 animate-spin" />}
                {loading ? t('Verifying...') : t('Verify')}
              </button>
              <button
                type="button"
                onClick={backToPassword}
                disabled={loading}
                className="w-full inline-flex justify-center items-center gap-2 text-sm text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-200"
              >
                <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
                {t('Back to sign in')}
              </button>
            </div>
          </form>
        ) : (
          <form className="mt-8 space-y-6" onSubmit={handleSubmit}>
            {errorBox}
            <div className="space-y-4">
              <div>
                <label htmlFor="username" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                  {t('username')}
                </label>
                <input
                  id="username"
                  name="username"
                  type="text"
                  required
                  autoComplete="username"
                  className={`mt-1 ${INPUT_CLASS}`}
                  placeholder={t('Enter your username')}
                  value={credentials.username}
                  onChange={handleChange('username')}
                  disabled={loading}
                />
              </div>

              <div>
                <label htmlFor="password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                  {t('password')}
                </label>
                <div className="mt-1 relative">
                  <input
                    id="password"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    required
                    autoComplete="current-password"
                    className={`${INPUT_CLASS} pe-10`}
                    placeholder={t('Enter your password')}
                    value={credentials.password}
                    onChange={handleChange('password')}
                    disabled={loading}
                  />
                  <button
                    type="button"
                    className="absolute inset-y-0 end-0 pe-3 flex items-center"
                    onClick={() => setShowPassword(!showPassword)}
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4 text-gray-400" />
                    ) : (
                      <Eye className="h-4 w-4 text-gray-400" />
                    )}
                  </button>
                </div>
              </div>
            </div>

            <div>
              <button
                type="submit"
                disabled={loading}
                className="group relative w-full flex justify-center items-center gap-2 py-2 px-4 border border-transparent text-sm font-medium rounded-md text-white bg-indigo-600 hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {loading && <Loader className="h-4 w-4 animate-spin" />}
                {loading ? t('Signing in...') : t('login')}
              </button>
            </div>

            <div className="text-center">
              <div className="text-sm text-gray-600 dark:text-gray-400 bg-gray-100 dark:bg-gray-800 p-3 rounded-md">
                <p className="font-medium">Demo Credentials:</p>
                <p>Username: admin</p>
                <p>Password: admin123</p>
              </div>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};

export default LoginPage;
