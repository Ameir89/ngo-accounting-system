// The browser's password check must match the server's policy
// (backend/utils/validators.py validate_password).
import { render, screen } from '@testing-library/react';
import PasswordRules, { PASSWORD_RULES, passwordMeetsRules } from '../components/Security/PasswordRules';
import { LanguageProvider } from '../contexts/LanguageContext';

describe('passwordMeetsRules', () => {
  it.each([
    ['Str0ng!Passw0rd', true],
    ['Aa1!aaaa', true], // exactly 8 characters
    ['Aa1!aaa', false], // 7 characters
    ['str0ng!passw0rd', false], // no upper case
    ['STR0NG!PASSW0RD', false], // no lower case
    ['Strong!Password', false], // no digit
    ['Str0ngPassw0rd', false], // no special character
    ['Str0ng_Passw0rd', false], // "_" is not in the server's special set
    ['', false],
  ])('%s -> %s', (password, expected) => {
    expect(passwordMeetsRules(password)).toBe(expected);
  });

  it('treats a missing password as failing', () => {
    expect(passwordMeetsRules(undefined)).toBe(false);
    expect(passwordMeetsRules(null)).toBe(false);
  });
});

describe('<PasswordRules />', () => {
  it('lists every rule and marks the ones that pass', () => {
    render(
      <LanguageProvider>
        <PasswordRules password="abcdefgh1" />
      </LanguageProvider>
    );
    const items = screen.getAllByRole('listitem');
    expect(items).toHaveLength(PASSWORD_RULES.length);
    const passed = items.filter((item) => item.className.includes('text-green-700'));
    expect(passed.map((item) => item.textContent)).toEqual(['At least 8 characters', 'At least one number']);
  });
});
