// frontend/src/components/Security/TwoFactorSetupRequired.jsx - mandatory 2FA
// setup. Shown instead of the app when the user's role requires 2FA and the
// user has not turned it on (login / me: two_factor_setup_required, or any
// 403 { code: 'two_factor_setup_required' }). It cannot be dismissed; the only
// ways out are finishing the setup or signing out.
import { LogOut, ShieldAlert } from 'lucide-react';
import { useState } from 'react';
import toast from 'react-hot-toast';
import { useAuth } from '../../contexts/AuthContext';
import { useLanguage } from '../../contexts/LanguageContext';
import TwoFactorEnrollment from './TwoFactorEnrollment';

const TwoFactorSetupRequired = () => {
  const { t } = useLanguage();
  const { user, logout, completeTwoFactorSetup } = useAuth();
  const [finishing, setFinishing] = useState(false);

  const handleComplete = async () => {
    setFinishing(true);
    try {
      await completeTwoFactorSetup();
      toast.success(t('Two-factor authentication is now on.'));
    } finally {
      setFinishing(false);
    }
  };

  return (
    <div className="min-h-screen bg-gray-50 px-4 py-12 dark:bg-gray-900">
      <div className="mx-auto max-w-xl rounded-lg bg-white p-6 shadow-sm dark:bg-gray-800">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-yellow-100 p-2 dark:bg-yellow-900/30">
            <ShieldAlert className="h-6 w-6 text-yellow-700 dark:text-yellow-400" />
          </div>
          <div className="min-w-0 flex-1">
            <h1 className="text-xl font-semibold text-gray-900 dark:text-white">
              {t('Two-factor authentication required')}
            </h1>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t('Your role requires two-factor authentication. Set it up to continue using the system.')}
            </p>
            {user?.username && (
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                {t('Signed in as')} <span dir="ltr">{user.username}</span>
              </p>
            )}
          </div>
        </div>

        <div className="mt-6">
          <TwoFactorEnrollment
            autoStart
            onComplete={handleComplete}
            doneLabel={finishing ? t('Loading...') : t('Continue')}
          />
        </div>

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

export default TwoFactorSetupRequired;
