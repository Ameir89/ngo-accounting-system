// The signed-in route table (src/routes.jsx) and its agreement with the menu.
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import Navigation from '../components/Layout/Navigation';
import { LanguageProvider } from '../contexts/LanguageContext';
import { useAuth } from '../hooks/useAuth';
import { APP_ROUTES, AuthenticatedRoutes } from '../routes';

jest.mock('../hooks/useAuth', () => ({ useAuth: jest.fn() }));

const grant = (permissions) =>
  useAuth.mockReturnValue({ user: { username: 'clerk' }, hasPermission: (p) => permissions.includes(p) });

const STUB_ROUTES = [
  { path: '/', Component: () => 'home page', permission: 'dashboard_read' },
  { path: '/journal-entries', Component: () => 'journals page', permission: 'journal_read' },
  { path: '/settings', Component: () => 'settings page' },
];

const renderRoutes = (path) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthenticatedRoutes routes={STUB_ROUTES} />
    </MemoryRouter>
  );

describe('<AuthenticatedRoutes />', () => {
  it('opens a page the user may see', () => {
    grant(['journal_read']);
    renderRoutes('/journal-entries');
    expect(screen.getByText('journals page')).toBeInTheDocument();
  });

  it('denies a page without its permission', () => {
    grant([]);
    renderRoutes('/journal-entries');
    expect(screen.getByText('Access denied')).toBeInTheDocument();
  });

  it('opens a page without a permission to every signed-in user', () => {
    grant([]);
    renderRoutes('/settings');
    expect(screen.getByText('settings page')).toBeInTheDocument();
  });

  it('sends an unknown path to the dashboard', () => {
    grant(['dashboard_read']);
    renderRoutes('/no-such-page');
    expect(screen.getByText('home page')).toBeInTheDocument();
  });
});

describe('APP_ROUTES', () => {
  it('has one entry per path, and only /settings is open to everyone', () => {
    const paths = APP_ROUTES.map((r) => r.path);
    expect(new Set(paths).size).toBe(paths.length);
    expect(APP_ROUTES.filter((r) => !r.permission && !r.anyOf).map((r) => r.path)).toEqual(['/settings']);
  });
});

// The menu must offer exactly the pages the route guard opens, with the same permissions.
describe('menu and routes agree', () => {
  const menuLinks = (permissions) => {
    grant(permissions);
    const view = render(
      <MemoryRouter>
        <LanguageProvider>
          <Navigation />
        </LanguageProvider>
      </MemoryRouter>
    );
    screen.queryAllByRole('button', { expanded: false }).forEach((button) => fireEvent.click(button));
    const hrefs = [...view.container.querySelectorAll('nav a[href]')].map((a) => a.getAttribute('href'));
    view.unmount();
    return [...new Set(hrefs)].sort();
  };

  const required = (route) => route.anyOf || (route.permission ? [route.permission] : []);

  it('every menu link is a route', () => {
    const everything = APP_ROUTES.flatMap(required);
    expect(menuLinks(everything)).toEqual(APP_ROUTES.map((r) => r.path).sort());
  });

  it.each(APP_ROUTES.filter((r) => r.permission || r.anyOf).map((r) => [r.path, r]))(
    '%s is in the menu exactly when its guard opens it',
    (path, route) => {
      required(route).forEach((permission) => {
        expect(menuLinks([permission])).toContain(path);
      });
      expect(menuLinks([])).not.toContain(path);
    }
  );

  it('without permissions only the settings page is offered', () => {
    expect(menuLinks([])).toEqual(['/settings']);
  });
});
