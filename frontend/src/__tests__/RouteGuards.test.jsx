// Route guards (components/Auth/RouteGuards.jsx), on react-router 7.
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { ProtectedRoute, RequirePermission } from '../components/Auth/RouteGuards';
import { useAuth } from '../hooks/useAuth';

vi.mock('../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../components/Security/PasswordChangeRequired', () => ({ default: () => 'password change screen' }));
vi.mock('../components/Security/TwoFactorSetupRequired', () => ({ default: () => '2FA setup screen' }));

const signedIn = (overrides = {}) => ({
  user: { username: 'clerk' },
  loading: false,
  passwordChangeRequired: false,
  twoFactorSetupRequired: false,
  hasPermission: () => true,
  ...overrides,
});

const renderProtected = () =>
  render(
    <MemoryRouter initialEntries={['/journal-entries']}>
      <Routes>
        <Route path="/login" element={<p>login page</p>} />
        <Route path="/*" element={<ProtectedRoute><p>the app</p></ProtectedRoute>} />
      </Routes>
    </MemoryRouter>
  );

describe('<ProtectedRoute />', () => {
  it('waits for the session check before deciding', () => {
    useAuth.mockReturnValue(signedIn({ user: null, loading: true }));
    renderProtected();
    expect(screen.getByText('Loading your dashboard...')).toBeInTheDocument();
    expect(screen.queryByText('login page')).not.toBeInTheDocument();
  });

  it('sends a visitor without a session to the login page', () => {
    useAuth.mockReturnValue(signedIn({ user: null }));
    renderProtected();
    expect(screen.getByText('login page')).toBeInTheDocument();
    expect(screen.queryByText('the app')).not.toBeInTheDocument();
  });

  it('shows the mandatory password change before anything else', () => {
    useAuth.mockReturnValue(signedIn({ passwordChangeRequired: true, twoFactorSetupRequired: true }));
    renderProtected();
    expect(screen.getByText('password change screen')).toBeInTheDocument();
    expect(screen.queryByText('the app')).not.toBeInTheDocument();
  });

  it('shows the 2FA setup when the role requires it', () => {
    useAuth.mockReturnValue(signedIn({ twoFactorSetupRequired: true }));
    renderProtected();
    expect(screen.getByText('2FA setup screen')).toBeInTheDocument();
  });

  it('shows the app to a signed-in user', () => {
    useAuth.mockReturnValue(signedIn());
    renderProtected();
    expect(screen.getByText('the app')).toBeInTheDocument();
  });
});

describe('<RequirePermission />', () => {
  const renderGuard = (granted, props) => {
    useAuth.mockReturnValue(signedIn({ hasPermission: (p) => granted.includes(p) }));
    render(<RequirePermission {...props}><p>the page</p></RequirePermission>);
  };

  it('shows the page with the permission', () => {
    renderGuard(['journal_read'], { permission: 'journal_read' });
    expect(screen.getByText('the page')).toBeInTheDocument();
  });

  it('denies the page without the permission', () => {
    renderGuard(['account_read'], { permission: 'journal_read' });
    expect(screen.getByText('Access denied')).toBeInTheDocument();
    expect(screen.queryByText('the page')).not.toBeInTheDocument();
  });

  it('anyOf: one of the permissions is enough, none is denied', () => {
    renderGuard(['voucher_read'], { anyOf: ['bank_account_read', 'voucher_read'] });
    expect(screen.getByText('the page')).toBeInTheDocument();
  });

  it('anyOf: denied when the user holds none of them', () => {
    renderGuard(['journal_read'], { anyOf: ['bank_account_read', 'voucher_read'] });
    expect(screen.getByText('Access denied')).toBeInTheDocument();
  });
});
