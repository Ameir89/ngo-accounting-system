// "Forgot password" and the reset page the e-mail links to (Phase 7).
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { LanguageProvider } from '../contexts/LanguageContext';
import { useAuth } from '../hooks/useAuth';
import { ForgotPasswordPage, ResetPasswordPage } from '../pages/PasswordReset';

jest.mock('../hooks/useAuth', () => ({ useAuth: jest.fn() }));
jest.mock('react-hot-toast', () => ({ __esModule: true, default: { success: jest.fn(), error: jest.fn() } }));

const renderAt = (path, auth) => {
  const value = {
    isAuthenticated: false,
    requestPasswordReset: jest.fn().mockResolvedValue({}),
    resetPassword: jest.fn().mockResolvedValue({}),
    ...auth,
  };
  useAuth.mockReturnValue(value);
  render(
    <LanguageProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
          <Route path="/login" element={<p>login page</p>} />
          <Route path="/" element={<p>dashboard</p>} />
        </Routes>
      </MemoryRouter>
    </LanguageProvider>
  );
  return value;
};

afterEach(() => window.history.replaceState(null, '', '/'));

describe('<ForgotPasswordPage />', () => {
  it('sends the trimmed address and shows the same answer whatever the result', async () => {
    const auth = renderAt('/forgot-password');
    const button = screen.getByRole('button', { name: 'Send reset link' });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: '  someone@example.org ' } });
    fireEvent.click(button);
    expect(await screen.findByText(/If an account uses this address/)).toBeInTheDocument();
    expect(auth.requestPasswordReset).toHaveBeenCalledWith('someone@example.org');
  });

  it('shows an error when the request fails', async () => {
    renderAt('/forgot-password', { requestPasswordReset: jest.fn().mockRejectedValue(new Error('Too many requests')) });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'someone@example.org' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many requests');
  });

  it('sends a signed-in user to the dashboard', () => {
    renderAt('/forgot-password', { isAuthenticated: true });
    expect(screen.getByText('dashboard')).toBeInTheDocument();
  });
});

describe('<ResetPasswordPage />', () => {
  it('takes the token out of the address bar and resets with it', async () => {
    // The page reads the token from window.location (the link from the e-mail)
    window.history.replaceState(null, '', '/reset-password?token=one-time-token');
    const auth = renderAt('/reset-password');
    expect(window.location.search).toBe(''); // not kept in the browser history

    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'N3w!Password' } });
    fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: 'N3w!Password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    await waitFor(() => expect(screen.getByText('login page')).toBeInTheDocument());
    expect(auth.resetPassword).toHaveBeenCalledWith({ token: 'one-time-token', password: 'N3w!Password' });
  });

  it('refuses a weak password before calling the server', () => {
    window.history.replaceState(null, '', '/reset-password?token=t');
    const auth = renderAt('/reset-password');
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'password' } });
    fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: 'password' } });
    const button = screen.getByRole('button', { name: 'Change password' });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(auth.resetPassword).not.toHaveBeenCalled();
  });

  it('explains an expired or reused link', async () => {
    window.history.replaceState(null, '', '/reset-password?token=used');
    renderAt('/reset-password', {
      resetPassword: jest.fn().mockRejectedValue(new Error('Invalid or expired reset token')),
    });
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'N3w!Password' } });
    fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: 'N3w!Password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid or expired reset token');
    expect(screen.queryByText('login page')).not.toBeInTheDocument();
  });

  it('without a token offers a new link', () => {
    renderAt('/reset-password');
    expect(screen.getByRole('alert')).toHaveTextContent('This reset link is not valid');
    expect(screen.getByRole('link', { name: 'Ask for a new link' })).toHaveAttribute('href', '/forgot-password');
  });
});
