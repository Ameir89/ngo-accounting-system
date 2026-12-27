// Mandatory password change screen (Phase 7).
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PasswordChangeRequired from '../components/Security/PasswordChangeRequired';
import { useAuth } from '../contexts/AuthContext';
import { LanguageProvider } from '../contexts/LanguageContext';

jest.mock('../contexts/AuthContext', () => ({ useAuth: jest.fn() }));
jest.mock('react-hot-toast', () => ({ __esModule: true, default: { success: jest.fn(), error: jest.fn() } }));

const renderScreen = (auth = {}) => {
  const value = {
    user: { username: 'clerk' },
    logout: jest.fn(),
    changePassword: jest.fn().mockResolvedValue({}),
    endSessionLocally: jest.fn(),
    ...auth,
  };
  useAuth.mockReturnValue(value);
  render(
    <LanguageProvider>
      <PasswordChangeRequired />
    </LanguageProvider>
  );
  return value;
};

const fill = (current, next, confirm) => {
  fireEvent.change(screen.getByLabelText('Temporary password'), { target: { value: current } });
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: next } });
  fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: confirm } });
};

const submitButton = () => screen.getByRole('button', { name: 'Change password' });

describe('<PasswordChangeRequired />', () => {
  it('shows who is signed in and keeps the button disabled until the form is valid', () => {
    renderScreen();
    expect(screen.getByText('clerk')).toBeInTheDocument();
    expect(submitButton()).toBeDisabled();

    fill('Temp0rary!', 'weak', 'weak');
    expect(submitButton()).toBeDisabled();

    fill('Temp0rary!', 'N3w!Password', 'N3w!Passwordx');
    expect(screen.getByText('The passwords do not match')).toBeInTheDocument();
    expect(submitButton()).toBeDisabled();

    fill('Temp0rary!', 'N3w!Password', 'N3w!Password');
    expect(screen.queryByText('The passwords do not match')).not.toBeInTheDocument();
    expect(submitButton()).toBeEnabled();
  });

  it('changes the password, then ends the local session', async () => {
    const auth = renderScreen();
    fill('Temp0rary!', 'N3w!Password', 'N3w!Password');
    fireEvent.click(submitButton());
    await waitFor(() => expect(auth.endSessionLocally).toHaveBeenCalledTimes(1));
    expect(auth.changePassword).toHaveBeenCalledWith({ currentPassword: 'Temp0rary!', newPassword: 'N3w!Password' });
  });

  it('shows the server error and keeps the session', async () => {
    const auth = renderScreen({ changePassword: jest.fn().mockRejectedValue(new Error('Current password is incorrect')) });
    fill('wrong', 'N3w!Password', 'N3w!Password');
    fireEvent.click(submitButton());
    expect(await screen.findByRole('alert')).toHaveTextContent('Current password is incorrect');
    expect(auth.endSessionLocally).not.toHaveBeenCalled();
    expect(submitButton()).toBeEnabled();
  });

  it('can sign out instead', () => {
    const auth = renderScreen();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(auth.logout).toHaveBeenCalledTimes(1);
  });
});
