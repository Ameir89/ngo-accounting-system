// The API layer: CSRF double-submit, one refresh then retry on 401, and the
// 403 codes that switch the app to a mandatory screen.
import axios from 'axios';
import api, { apiService, CSRF_ACCESS_COOKIE, CSRF_REFRESH_COOKIE } from '../services/api';

jest.mock('react-hot-toast', () => ({ __esModule: true, default: { success: jest.fn(), error: jest.fn() } }));

const clearCookies = () => {
  document.cookie.split(';').forEach((cookie) => {
    const name = cookie.split('=')[0].trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  });
};

// An adapter that answers from a list of [status, data] pairs, recording each request.
const answer = (...responses) => {
  const sent = [];
  api.defaults.adapter = jest.fn((config) => {
    sent.push(config);
    const [status, data] = responses.shift() || [200, {}];
    const response = { status, data, headers: {}, config, statusText: String(status) };
    if (status >= 400) {
      const error = new Error(`Request failed with status code ${status}`);
      error.config = config;
      error.response = response;
      error.isAxiosError = true;
      return Promise.reject(error);
    }
    return Promise.resolve(response);
  });
  return sent;
};

let events;
const record = (event) => events.push(event.type);
const EVENTS = ['auth:logout', 'auth:2fa-required', 'auth:password-change-required'];

// Each test starts signed in: "session expired" is reported once per session.
beforeEach(async () => {
  clearCookies();
  answer([200, { user: { username: 'clerk' }, expires_in: 900 }]);
  await apiService.auth.login({ username: 'clerk', password: 'x' });
  events = [];
  EVENTS.forEach((name) => window.addEventListener(name, record));
  jest.spyOn(console, 'error').mockImplementation(() => {});
  jest.spyOn(console, 'log').mockImplementation(() => {});
});

afterEach(() => {
  EVENTS.forEach((name) => window.removeEventListener(name, record));
  jest.restoreAllMocks();
});

describe('CSRF', () => {
  it('sends the CSRF cookie on state-changing requests only, with the cookies', async () => {
    document.cookie = `${CSRF_ACCESS_COOKIE}=csrf-123; path=/`;
    const sent = answer([200, {}], [200, {}]);
    await api.post('/journals', { a: 1 });
    await api.get('/journals');
    expect(sent[0].headers['X-CSRF-TOKEN']).toBe('csrf-123');
    expect(sent[1].headers['X-CSRF-TOKEN']).toBeUndefined();
    expect(sent[0].withCredentials).toBe(true);
  });
});

describe('401', () => {
  it('refreshes once and retries the request', async () => {
    document.cookie = `${CSRF_REFRESH_COOKIE}=refresh-csrf; path=/`;
    const refresh = jest.spyOn(axios, 'post').mockResolvedValue({ data: { expires_in: 900 } });
    const sent = answer([401, { message: 'expired' }], [200, { ok: true }]);
    const response = await api.get('/accounts');
    expect(response.data).toEqual({ ok: true });
    expect(sent).toHaveLength(2);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(refresh.mock.calls[0][0]).toMatch(/\/auth\/refresh$/);
    expect(refresh.mock.calls[0][2].headers['X-CSRF-TOKEN']).toBe('refresh-csrf');
    expect(events).toEqual([]);
  });

  it('signs out when there is no refresh session', async () => {
    const refresh = jest.spyOn(axios, 'post');
    answer([401, {}]);
    await expect(api.get('/accounts')).rejects.toHaveProperty('response.status', 401);
    expect(refresh).not.toHaveBeenCalled();
    expect(events).toEqual(['auth:logout']);
  });

  it('signs out when the request is still refused after a refresh', async () => {
    document.cookie = `${CSRF_REFRESH_COOKIE}=refresh-csrf; path=/`;
    jest.spyOn(axios, 'post').mockResolvedValue({ data: { expires_in: 900 } });
    answer([401, {}], [401, {}]);
    await expect(api.get('/accounts')).rejects.toHaveProperty('response.status', 401);
    expect(events).toEqual(['auth:logout']);
  });

  it('does not refresh for the login request itself', async () => {
    document.cookie = `${CSRF_REFRESH_COOKIE}=refresh-csrf; path=/`;
    const refresh = jest.spyOn(axios, 'post');
    answer([401, { message: 'Invalid credentials' }]);
    await expect(api.post('/auth/login', {})).rejects.toHaveProperty('response.status', 401);
    expect(refresh).not.toHaveBeenCalled();
    expect(events).toEqual([]);
  });
});

describe('403 codes', () => {
  it.each([
    ['password_change_required', 'auth:password-change-required'],
    ['two_factor_setup_required', 'auth:2fa-required'],
  ])('%s dispatches %s', async (code, event) => {
    answer([403, { code, message: 'blocked' }]);
    await expect(api.get('/dashboard')).rejects.toHaveProperty('response.status', 403);
    expect(events).toEqual([event]);
  });

  it('an ordinary 403 dispatches nothing', async () => {
    answer([403, { message: 'Insufficient permissions' }]);
    await expect(api.get('/dashboard')).rejects.toHaveProperty('response.status', 403);
    expect(events).toEqual([]);
  });
});
