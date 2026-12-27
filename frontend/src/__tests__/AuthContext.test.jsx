// Session state: restored from the server, never from browser storage, and
// driven by the events the API layer dispatches.
import { act, render, screen, waitFor } from '@testing-library/react';
import { AuthProvider, useAuth } from '../contexts/AuthContext';
import { authService } from '../services/auth';

jest.mock('../services/auth', () => ({
  getRoleName: (user) => user?.role?.name || user?.role || null,
  authService: {
    restoreSession: jest.fn(),
    refreshUserData: jest.fn(),
    login: jest.fn(),
    logout: jest.fn(),
    hasPermission: jest.fn(() => false),
  },
}));
jest.mock('../services/queryClient', () => ({ queryClient: { clear: jest.fn(), invalidateQueries: jest.fn() } }));

const State = () => {
  const auth = useAuth();
  return (
    <dl>
      <dt>user</dt>
      <dd data-testid="user">{auth.user ? auth.user.username : 'none'}</dd>
      <dd data-testid="initialized">{String(auth.isInitialized)}</dd>
      <dd data-testid="password">{String(auth.passwordChangeRequired)}</dd>
      <dd data-testid="twofactor">{String(auth.twoFactorSetupRequired)}</dd>
      <dd data-testid="role">{auth.userRole}</dd>
      <button type="button" onClick={() => auth.login({ username: 'clerk', password: 'x' }).catch(() => {})}>
        login
      </button>
      <button type="button" onClick={() => auth.logout()}>logout</button>
    </dl>
  );
};

const renderProvider = () =>
  render(
    <AuthProvider>
      <State />
    </AuthProvider>
  );

const fire = (name) => act(() => { window.dispatchEvent(new CustomEvent(name)); });

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe('<AuthProvider />', () => {
  it('restores the session from the server and stores nothing in the browser', async () => {
    authService.restoreSession.mockResolvedValue({ username: 'manager', role: { name: 'Manager' } });
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('initialized')).toHaveTextContent('true'));
    expect(screen.getByTestId('user')).toHaveTextContent('manager');
    expect(screen.getByTestId('role')).toHaveTextContent('Manager');
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it('shows the mandatory screens when the API layer reports them', async () => {
    authService.restoreSession.mockResolvedValue({ username: 'clerk' });
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('clerk'));
    expect(screen.getByTestId('password')).toHaveTextContent('false');

    fire('auth:password-change-required');
    expect(screen.getByTestId('password')).toHaveTextContent('true');
    fire('auth:2fa-required');
    expect(screen.getByTestId('twofactor')).toHaveTextContent('true');

    fire('auth:logout'); // e.g. the refresh failed
    expect(screen.getByTestId('user')).toHaveTextContent('none');
    expect(screen.getByTestId('password')).toHaveTextContent('false');
    expect(screen.getByTestId('twofactor')).toHaveTextContent('false');
  });

  it('ignores the events while nobody is signed in', async () => {
    authService.restoreSession.mockResolvedValue(null);
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('initialized')).toHaveTextContent('true'));
    fire('auth:password-change-required');
    fire('auth:2fa-required');
    expect(screen.getByTestId('password')).toHaveTextContent('false');
    expect(screen.getByTestId('twofactor')).toHaveTextContent('false');
  });

  it('takes password_change_required from the signed-in user', async () => {
    authService.restoreSession.mockResolvedValue(null);
    authService.login.mockResolvedValue({ requires2fa: false, user: { username: 'clerk' } });
    authService.refreshUserData.mockResolvedValue({ username: 'clerk', password_change_required: true });
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('initialized')).toHaveTextContent('true'));
    act(() => screen.getByText('login').click());
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('clerk'));
    expect(screen.getByTestId('password')).toHaveTextContent('true');
  });

  it('clears the user on logout even when the server call fails', async () => {
    authService.restoreSession.mockResolvedValue({ username: 'clerk' });
    authService.logout.mockResolvedValue(false); // authService.logout reports failure, never throws
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('clerk'));
    const { queryClient } = jest.requireMock('../services/queryClient');
    await act(async () => {
      screen.getByText('logout').click();
    });
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('none'));
    expect(queryClient.clear).toHaveBeenCalled();
  });
});
