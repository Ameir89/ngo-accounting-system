// frontend/src/components/Security/PasswordRules.jsx - the server's password
// policy (backend utils/validators.validate_password), checked as the user
// types. The server checks again; this only gives early feedback.
import { Check, X } from 'lucide-react';
import { useLanguage } from '../../contexts/LanguageContext';

export const PASSWORD_RULES = [
  { key: 'length', label: 'At least 8 characters', test: (p) => p.length >= 8 },
  { key: 'case', label: 'Upper- and lower-case letters', test: (p) => /[a-z]/.test(p) && /[A-Z]/.test(p) },
  { key: 'digit', label: 'At least one number', test: (p) => /\d/.test(p) },
  { key: 'special', label: 'At least one special character', test: (p) => /[!@#$%^&*(),.?":{}|<>]/.test(p) },
];

export const passwordMeetsRules = (password) => PASSWORD_RULES.every((rule) => rule.test(password || ''));

const PasswordRules = ({ password }) => {
  const { t } = useLanguage();
  return (
    <ul className="mt-2 space-y-1 text-xs">
      {PASSWORD_RULES.map((rule) => {
        const ok = rule.test(password || '');
        return (
          <li
            key={rule.key}
            className={`flex items-center gap-1 ${ok ? 'text-green-700 dark:text-green-400' : 'text-gray-500 dark:text-gray-400'}`}
          >
            {ok ? <Check className="h-3 w-3" /> : <X className="h-3 w-3" />}
            {t(rule.label)}
          </li>
        );
      })}
    </ul>
  );
};

export default PasswordRules;
