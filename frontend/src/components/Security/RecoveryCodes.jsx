// frontend/src/components/Security/RecoveryCodes.jsx - one-time display of
// 2FA recovery codes (after enabling 2FA or regenerating the codes). The
// codes live only in component state and are dropped when it unmounts.
import { AlertTriangle, Copy, Download } from 'lucide-react';
import { useState } from 'react';
import toast from 'react-hot-toast';
import { useLanguage } from '../../contexts/LanguageContext';

const RecoveryCodes = ({ codes = [], username, onDone, doneLabel }) => {
  const { t } = useLanguage();
  const [saved, setSaved] = useState(false);

  const text = codes.join('\n');

  const copyCodes = async () => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(t('Copied to clipboard'));
    } catch {
      toast.error(t('Could not copy; select the text and copy it manually'));
    }
  };

  const downloadCodes = () => {
    const header = [
      t('Two-factor recovery codes'),
      username ? `${t('User')}: ${username}` : null,
      `${t('Generated')}: ${new Date().toISOString()}`,
      t('Each code can be used once.'),
      '',
    ].filter((line) => line !== null);
    const blob = new Blob([[...header, text, ''].join('\n')], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'recovery-codes.txt';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3 rounded-md border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-200">
        <AlertTriangle className="h-5 w-5 flex-shrink-0" />
        <div>
          <p className="font-medium">{t('Store these recovery codes safely')}</p>
          <p className="mt-1">
            {t('They are shown only once. Each code signs you in a single time if you lose access to your authenticator app.')}
          </p>
        </div>
      </div>

      <ul
        dir="ltr"
        className="grid grid-cols-2 gap-2 rounded-md bg-gray-100 p-4 font-mono text-sm text-gray-900 select-all dark:bg-gray-700 dark:text-gray-100"
      >
        {codes.map((code) => (
          <li key={code} className="text-center">{code}</li>
        ))}
      </ul>

      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={copyCodes} className="btn-secondary inline-flex items-center gap-2">
          <Copy className="h-4 w-4" />
          {t('Copy codes')}
        </button>
        <button type="button" onClick={downloadCodes} className="btn-secondary inline-flex items-center gap-2">
          <Download className="h-4 w-4" />
          {t('Download (.txt)')}
        </button>
      </div>

      {onDone && (
        <>
          <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
              checked={saved}
              onChange={(e) => setSaved(e.target.checked)}
            />
            {t('I have stored my recovery codes in a safe place')}
          </label>
          <div className="flex justify-end">
            <button type="button" className="btn-primary" disabled={!saved} onClick={onDone}>
              {doneLabel || t('Done')}
            </button>
          </div>
        </>
      )}
    </div>
  );
};

export default RecoveryCodes;
