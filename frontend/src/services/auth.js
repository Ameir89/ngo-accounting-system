// frontend/src/services/auth.js - authentication service on top of the
// cookie session. The browser holds the session in httpOnly cookies, so
// "am I signed in?" is answered by GET /auth/me, never by reading a token.
import { apiService, sessionUtils } from './api';

/**
 * Role name and permissions of a user object as returned by the API.
 * Login returns { role: { name }, permissions: [...] };
 * /auth/me returns { role: { name, permissions: [...] }, permissions: [...] }.
 */
export const getRoleName = (user) => {
  if (!user) return null;
  if (typeof user.role === 'string') return user.role;
  return user.role?.name || user.role_name || null;
};

export const getUserPermissions = (user) => {
  if (!user) return [];
  const permissions = user.permissions || user.role?.permissions || [];
  return Array.isArray(permissions) ? permissions : [];
};

const errorMessage = (error, fallback) =>
  error?.response?.data?.message || error?.message || fallback;

export const authService = {
  /**
   * Password step. Resolves to { user } when signed in, or to
   * { requires2fa: true, mfaToken, expiresIn } when a 2FA code is needed.
   * Rejects with the axios error (status and server message are kept).
   */
  login: async ({ username, password }) => {
    if (!username || !password) {
      throw new Error('Username and password are required');
    }
    sessionUtils.clearSessionState();
    return apiService.auth.login({ username, password });
  },

  /** Code step: { mfa_token, code } or { mfa_token, recovery_code } -> { user }. */
  loginTwoFactor: (data) => apiService.auth.loginTwoFactor(data),

  logout: async () => {
    try {
      await apiService.auth.logout();
      return true;
    } catch (error) {
      console.error('Logout error:', error);
      sessionUtils.clearSessionState();
      return false;
    }
  },

  /**
   * Restore the session on page load: the cookies are invisible to JS, so ask
   * the server. A 401 is retried once through /auth/refresh by the API layer.
   * Resolves to the user, or null when there is no session.
   */
  restoreSession: async () => {
    try {
      const response = await apiService.auth.getMe({ silent: true });
      return response.data?.user || null;
    } catch {
      return null;
    }
  },

  /** Latest user data from /auth/me (null on failure). */
  refreshUserData: async () => {
    try {
      const response = await apiService.auth.getMe();
      return response.data?.user || null;
    } catch (error) {
      console.warn('Failed to refresh user data:', errorMessage(error, ''));
      return null;
    }
  },

  changePassword: async ({ currentPassword, newPassword }) => {
    if (!currentPassword || !newPassword) {
      throw new Error('Current password and new password are required');
    }
    try {
      const response = await apiService.auth.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      return response.data;
    } catch (error) {
      throw new Error(errorMessage(error, 'Failed to change password'), { cause: error });
    }
  },

  requestPasswordReset: async (email) => {
    if (!email) throw new Error('Email is required');
    try {
      const response = await apiService.auth.forgotPassword({ email });
      return response.data;
    } catch (error) {
      throw new Error(errorMessage(error, 'Failed to request password reset'), { cause: error });
    }
  },

  resetPassword: async ({ token, password }) => {
    if (!token || !password) {
      throw new Error('Reset token and new password are required');
    }
    try {
      const response = await apiService.auth.resetPassword({
        token,
        new_password: password,
      });
      return response.data;
    } catch (error) {
      throw new Error(errorMessage(error, 'Failed to reset password'), { cause: error });
    }
  },

  clearSession: () => {
    sessionUtils.clearSessionState();
    return true;
  },

  /**
   * Permission check for the UI only: the server stays the authority.
   */
  hasPermission: (permission, user) => {
    if (!user) return false;
    if (!permission) return true;
    const permissions = getUserPermissions(user);
    return permissions.includes('*') || permissions.includes(permission);
  },
};

export const authUtils = {
  requirePermission: (permission, user) => {
    if (!authService.hasPermission(permission, user)) {
      throw new Error(`Permission "${permission}" required`);
    }
  },
  isAdmin: (user) => getRoleName(user) === 'Administrator',
  isFinancialManager: (user) => getRoleName(user) === 'Financial Manager',
};

export default authService;
