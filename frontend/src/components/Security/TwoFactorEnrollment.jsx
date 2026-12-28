// frontend/src/components/Security/TwoFactorEnrollment.jsx - turn on TOTP 2FA:
// POST /auth/2fa/setup (QR code + secret) -> POST /auth/2fa/enable { code }
// -> show the recovery codes once.
import { KeyRound, Loader, ShieldCheck } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../contexts/AuthContext';
import { useLanguage } from '../../contexts/LanguageContext';
import { useEnableTwoFactor, useSetupTwoFactor } from '../../hooks/useApi/security';
import RecoveryCodes from './RecoveryCodes';

export const cleanTotpCode = (value) => value.replace(/\D/g, '').slice(0, 6);
export const cleanRecoveryCode = (value) =>
  value.toUpperCase().replace(/[^A-Z0-9-]/g, '').slice(0, 11);

/**
 * onComplete(): called after the user confirmed they saved the recovery codes.
 * onCancel: optional (the mandatory setup screen has no cancel).
 * autoStart: request the QR code right away.
 */
const TwoFactorEnrollment = ({ onComplete, onCancel, autoStart = false, doneLabel }) => {
  const { t } = useLanguage();
  const { user } = useAuth();
  const setup = useSetupTwoFactor();
  const enable = useEnableTwoFactor();

  const [step, setStep] = useState('intro'); // intro | scan | codes
  const [secretInfo, setSecretInfo] = useState(null); // { secret, otpauth_uri, qr_code }
  const [code, setCode] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState([]);
  const startedRef = useRef(false);

  const start = async () => {
    try {
      const response = await setup.mutateAsync();
      setSecretInfo(response.data);
      setCode('');
      setStep('scan');
    } catch {
      // The API layer reported the error.
    }
  };

  useEffect(() => {
    if (autoStart && !startedRef.current) {
      startedRef.current = true;
      start();
    }
    // Once, on mount, when autoStart is set (startedRef guards against StrictMode's second run);
    // start is recreated every render and must not re-trigger it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart]);

  const verify = async (e) => {
    e.preventDefault();
    if (code.length !== 6) return;
    try {
      const response = await enable.mutateAsync({ code });
      setSecretInfo(null); // the secret is no longer needed
      setRecoveryCodes(response.data?.recovery_codes || []);
      setStep('codes');
    } catch {
      setCode('');
    }
  };

  if (step === 'codes') {
    return (
      <div className="space-y-4">
        <div className="flex items-center gap-2 text-green-700 dark:text-green-400">
          <ShieldCheck className="h-5 w-5" />
          <p className="font-medium">{t('Two-factor authentication is now on.')}</p>
        </div>
        <RecoveryCodes
          codes={recoveryCodes}
          username={user?.username}
          doneLabel={doneLabel}
          onDone={() => {
            setRecoveryCodes([]);
            onComplete?.();
          }}
        />
      </div>
    );
  }

  if (step === 'scan' && secretInfo) {
    return (
      <form onSubmit={verify} className="space-y-4">
        <ol className="list-decimal space-y-1 ps-5 text-sm text-gray-700 dark:text-gray-300">
          <li>{t('Open an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password, ...).')}</li>
          <li>{t('Scan the QR code, or enter the key manually.')}</li>
          <li>{t('Enter the 6-digit code the app shows.')}</li>
        </ol>

        <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-start">
          {secretInfo.qr_code && (
            <img
              src={secretInfo.qr_code}
              alt={t('QR code for your authenticator app')}
              className="h-44 w-44 rounded-md border border-gray-200 bg-white p-2 dark:border-gray-600"
            />
          )}
          <div className="min-w-0 flex-1 space-y-2">
            <p className="text-sm font-medium text-gray-700 dark:text-gray-300">{t('Setup key')}</p>
            <code
              dir="ltr"
              className="block break-all rounded-sm bg-gray-100 px-3 py-2 font-mono text-sm text-gray-900 select-all dark:bg-gray-700 dark:text-gray-100"
            >
              {secretInfo.secret}
            </code>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              {t('Time-based (TOTP), 6 digits, 30 seconds.')}
            </p>
          </div>
        </div>

        <div>
          <label htmlFor="totp-enroll-code" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            {t('Verification code')}
          </label>
          <input
            id="totp-enroll-code"
            dir="ltr"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]{6}"
            maxLength={6}
            value={code}
            onChange={(e) => setCode(cleanTotpCode(e.target.value))}
            className="form-input mt-1 w-40 text-center font-mono tracking-widest"
            placeholder="123456"
            required
            autoFocus
          />
        </div>

        <div className="flex flex-wrap justify-end gap-2">
          {onCancel && (
            <button type="button" className="btn-secondary" onClick={onCancel} disabled={enable.isLoading}>
              {t('Cancel')}
            </button>
          )}
          <button type="submit" className="btn-primary inline-flex items-center gap-2" disabled={code.length !== 6 || enable.isLoading}>
            {enable.isLoading && <Loader className="h-4 w-4 animate-spin" />}
            {t('Verify and turn on')}
          </button>
        </div>
      </form>
    );
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-gray-700 dark:text-gray-300">
        {t('Two-factor authentication asks for a code from an authenticator app on your phone each time you sign in, in addition to your password.')}
      </p>
      <div className="flex flex-wrap justify-end gap-2">
        {onCancel && (
          <button type="button" className="btn-secondary" onClick={onCancel} disabled={setup.isLoading}>
            {t('Cancel')}
          </button>
        )}
        <button type="button" className="btn-primary inline-flex items-center gap-2" onClick={start} disabled={setup.isLoading}>
          {setup.isLoading ? <Loader className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
          {t('Set up two-factor authentication')}
        </button>
      </div>
    </div>
  );
};

export default TwoFactorEnrollment;
