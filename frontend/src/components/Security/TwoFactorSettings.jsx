// frontend/src/components/Security/TwoFactorSettings.jsx - self-service 2FA
// in Settings > Security: status, enable, disable, new recovery codes.
import { Loader, ShieldCheck, ShieldOff } from 'lucide-react';
import { useState } from 'react';
import toast from 'react-hot-toast';
import { useAuth } from '../../contexts/AuthContext';
import { useLanguage } from '../../contexts/LanguageContext';
import {
  useDisableTwoFactor,
  useRegenerateRecoveryCodes,
  useTwoFactorStatus,
} from '../../hooks/useApi/security';
import ErrorMessage from '../UI/ErrorMessage';
import LoadingSpinner from '../UI/LoadingSpinner';
import Modal from '../UI/Modal';
import RecoveryCodes from './RecoveryCodes';
import TwoFactorEnrollment, { cleanRecoveryCode, cleanTotpCode } from './TwoFactorEnrollment';

// Password plus a current code (or a recovery code) for sensitive changes.
const ConfirmIdentityForm = ({ submitLabel, danger, loading, onSubmit, onCancel }) => {
  const { t } = useLanguage();
  const [password, setPassword] = useState('');
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState('');

  const ready = password && (useRecovery ? code.length >= 10 : code.length === 6);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!ready) return;
    onSubmit(useRecovery ? { password, recovery_code: code } : { password, code });
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <label htmlFor="tfa-confirm-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
          {t('Current Password')} *
        </label>
        <input
          id="tfa-confirm-password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="form-input mt-1"
          required
        />
      </div>
      <div>
        <label htmlFor="tfa-confirm-code" className="block text-sm font-medium text-gray-700 dark:text-gray-300">
          {useRecovery ? t('Recovery code') : t('Authentication code')} *
        </label>
        <input
          id="tfa-confirm-code"
          dir="ltr"
          type="text"
          inputMode={useRecovery ? 'text' : 'numeric'}
          autoComplete="one-time-code"
          value={code}
          onChange={(e) => setCode(useRecovery ? cleanRecoveryCode(e.target.value) : cleanTotpCode(e.target.value))}
          className="form-input mt-1 w-48 text-center font-mono tracking-widest"
          placeholder={useRecovery ? 'XXXXX-XXXXX' : '123456'}
          required
        />
        <button
          type="button"
          className="mt-2 block text-sm text-indigo-600 hover:underline dark:text-indigo-400"
          onClick={() => {
            setUseRecovery((prev) => !prev);
            setCode('');
          }}
        >
          {useRecovery ? t('Use a code from the authenticator app') : t('Use a recovery code instead')}
        </button>
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onCancel} disabled={loading}>
          {t('Cancel')}
        </button>
        <button
          type="submit"
          className={`${danger ? 'btn-danger' : 'btn-primary'} inline-flex items-center gap-2`}
          disabled={!ready || loading}
        >
          {loading && <Loader className="h-4 w-4 animate-spin" />}
          {submitLabel}
        </button>
      </div>
    </form>
  );
};

const TwoFactorSettings = () => {
  const { t, formatDate } = useLanguage();
  const { user, refreshUserData } = useAuth();
  const statusQuery = useTwoFactorStatus();
  const disable = useDisableTwoFactor();
  const regenerate = useRegenerateRecoveryCodes();

  const [mode, setMode] = useState(null); // null | 'enroll' | 'disable' | 'regenerate'
  const [newCodes, setNewCodes] = useState(null);

  const status = statusQuery.data;

  const closeModal = () => {
    setMode(null);
    setNewCodes(null);
  };

  const handleDisable = async (data) => {
    try {
      await disable.mutateAsync(data);
      toast.success(t('Two-factor authentication turned off'));
      closeModal();
      refreshUserData();
    } catch {
      // The API layer reported the error (wrong password or code).
    }
  };

  const handleRegenerate = async (data) => {
    try {
      const response = await regenerate.mutateAsync(data);
      setNewCodes(response.data?.recovery_codes || []);
    } catch {
      // The API layer reported the error.
    }
  };

  const handleEnrolled = () => {
    closeModal();
    statusQuery.refetch();
    refreshUserData();
  };

  let body;
  if (statusQuery.isLoading) {
    body = <LoadingSpinner size="sm" />;
  } else if (statusQuery.isError) {
    body = (
      <ErrorMessage
        message={t('Failed to load two-factor status')}
        onRetry={() => statusQuery.refetch()}
      />
    );
  } else if (status?.enabled) {
    body = (
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <span className="badge badge-success inline-flex items-center gap-1">
            <ShieldCheck className="h-3 w-3" />
            {t('On')}
          </span>
          {status.enabled_at && (
            <span className="text-sm text-gray-500 dark:text-gray-400">
              {t('Since')} {formatDate(status.enabled_at)}
            </span>
          )}
        </div>
        <dl className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Recovery codes left')}</dt>
            <dd className={`text-sm ${status.recovery_codes_remaining <= 2 ? 'text-red-600 dark:text-red-400' : 'text-gray-900 dark:text-gray-100'}`}>
              {status.recovery_codes_remaining}
            </dd>
          </div>
          {status.required_by_role && (
            <div>
              <dt className="text-sm font-medium text-gray-500 dark:text-gray-400">{t('Required by your role')}</dt>
              <dd className="text-sm text-gray-900 dark:text-gray-100">{t('Yes; it cannot be turned off.')}</dd>
            </div>
          )}
        </dl>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-secondary" onClick={() => setMode('regenerate')}>
            {t('New recovery codes')}
          </button>
          {!status.required_by_role && (
            <button type="button" className="btn-danger inline-flex items-center gap-2" onClick={() => setMode('disable')}>
              <ShieldOff className="h-4 w-4" />
              {t('Turn off two-factor authentication')}
            </button>
          )}
        </div>
      </div>
    );
  } else {
    body = (
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <span className="badge badge-gray">{t('Off')}</span>
          {status?.required_by_role && (
            <span className="text-sm text-red-600 dark:text-red-400">{t('Your role requires two-factor authentication.')}</span>
          )}
        </div>
        <button type="button" className="btn-primary" onClick={() => setMode('enroll')}>
          {t('Set up two-factor authentication')}
        </button>
      </div>
    );
  }

  return (
    <div>
      <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('Two-factor authentication')}</h3>
      <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
        {t('Protect your account with a code from an authenticator app in addition to your password.')}
      </p>
      <div className="mt-6">{body}</div>

      <Modal
        isOpen={mode === 'enroll'}
        onClose={closeModal}
        title={t('Set up two-factor authentication')}
        size="lg"
        closeOnOverlayClick={false}
      >
        {mode === 'enroll' && (
          <TwoFactorEnrollment autoStart onCancel={closeModal} onComplete={handleEnrolled} />
        )}
      </Modal>

      <Modal
        isOpen={mode === 'disable'}
        onClose={closeModal}
        title={t('Turn off two-factor authentication')}
        size="md"
      >
        {mode === 'disable' && (
          <ConfirmIdentityForm
            danger
            submitLabel={t('Turn off')}
            loading={disable.isLoading}
            onSubmit={handleDisable}
            onCancel={closeModal}
          />
        )}
      </Modal>

      <Modal
        isOpen={mode === 'regenerate'}
        onClose={closeModal}
        title={t('New recovery codes')}
        size="md"
        closeOnOverlayClick={!newCodes}
      >
        {mode === 'regenerate' && !newCodes && (
          <div className="space-y-4">
            <p className="text-sm text-gray-700 dark:text-gray-300">
              {t('Your current recovery codes stop working when new ones are generated.')}
            </p>
            <ConfirmIdentityForm
              submitLabel={t('Generate new codes')}
              loading={regenerate.isLoading}
              onSubmit={handleRegenerate}
              onCancel={closeModal}
            />
          </div>
        )}
        {mode === 'regenerate' && newCodes && (
          <RecoveryCodes codes={newCodes} username={user?.username} onDone={closeModal} />
        )}
      </Modal>
    </div>
  );
};

export default TwoFactorSettings;
