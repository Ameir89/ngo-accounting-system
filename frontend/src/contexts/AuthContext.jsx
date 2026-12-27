// frontend/src/contexts/AuthContext.jsx - signed-in user state.
//
// The session is a pair of httpOnly cookies managed by the server; this
// context only keeps the user profile in memory. On load the session is
// restored with GET /auth/me (the API layer retries a 401 once through
// /auth/refresh). Nothing about the session is written to browser storage.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { authService, getRoleName } from '../services/auth';
import { queryClient } from '../services/queryClient';

const AuthContext = createContext();

export const useAuthContext = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuthContext must be used within an AuthProvider');
  }
  return context;
};

const USER_REFRESH_INTERVAL_MS = 5 * 60 * 1000;

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [isInitialized, setIsInitialized] = useState(false);
  const [error, setError] = useState(null);
  // Set when any request answers 403 two_factor_setup_required.
  const [twoFactorForced, setTwoFactorForced] = useState(false);
  // Set when any request answers 403 password_change_required (Phase 7).
  const [passwordChangeForced, setPasswordChangeForced] = useState(false);

  const initializationRef = useRef(false);
  const userRef = useRef(null);
  userRef.current = user;

  const clearAuthState = useCallback(() => {
    setUser(null);
    setTwoFactorForced(false);
    setPasswordChangeForced(false);
    queryClient.clear();
  }, []);

  // Restore the session from the cookies on first load.
  useEffect(() => {
    if (initializationRef.current) return;
    initializationRef.current = true;

    authService
      .restoreSession()
      .then((restored) => setUser(restored))
      .catch(() => setUser(null))
      .finally(() => {
        setLoading(false);
        setIsInitialized(true);
      });
  }, []);

  // Events from the API layer.
  useEffect(() => {
    const onLogout = () => clearAuthState();
    const onTwoFactorRequired = () => {
      if (userRef.current) setTwoFactorForced(true);
    };
    const onPasswordChangeRequired = () => {
      if (userRef.current) setPasswordChangeForced(true);
    };
    window.addEventListener('auth:logout', onLogout);
    window.addEventListener('auth:2fa-required', onTwoFactorRequired);
    window.addEventListener('auth:password-change-required', onPasswordChangeRequired);
    return () => {
      window.removeEventListener('auth:logout', onLogout);
      window.removeEventListener('auth:2fa-required', onTwoFactorRequired);
      window.removeEventListener('auth:password-change-required', onPasswordChangeRequired);
    };
  }, [clearAuthState]);

  // Keep permissions / 2FA status current while signed in.
  const signedIn = !!user;
  useEffect(() => {
    if (!signedIn) return undefined;
    const interval = setInterval(() => {
      authService.refreshUserData().then((fresh) => {
        if (fresh) setUser(fresh);
      });
    }, USER_REFRESH_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [signedIn]);

  // The login response carries a shorter user object than /auth/me.
  const finishSignIn = useCallback(async (loginUser) => {
    const fresh = await authService.refreshUserData();
    const signedInUser = fresh || loginUser;
    setTwoFactorForced(false);
    setPasswordChangeForced(false);
    setUser(signedInUser);
    return signedInUser;
  }, []);

  /**
   * Password step. Resolves to { requires2fa: true, mfaToken, expiresIn }
   * when a second factor is needed, otherwise to { user }.
   */
  const login = useCallback(async (credentials) => {
    setError(null);
    try {
      const result = await authService.login(credentials);
      if (result.requires2fa) return result;
      const signedInUser = await finishSignIn(result.user);
      return { requires2fa: false, user: signedInUser };
    } catch (err) {
      setError(err?.response?.data?.message || err.message);
      throw err;
    }
  }, [finishSignIn]);

  /** Code step: { mfa_token, code } or { mfa_token, recovery_code }. */
  const loginTwoFactor = useCallback(async (data) => {
    setError(null);
    try {
      const result = await authService.loginTwoFactor(data);
      const signedInUser = await finishSignIn(result.user);
      return { user: signedInUser };
    } catch (err) {
      setError(err?.response?.data?.message || err.message);
      throw err;
    }
  }, [finishSignIn]);

  const handleLogout = useCallback(async () => {
    setError(null);
    try {
      await authService.logout();
    } finally {
      clearAuthState();
    }
  }, [clearAuthState]);

  // Local update after the user edited their own profile.
  const updateUser = useCallback((userData) => {
    if (!userData || typeof userData !== 'object') return false;
    setUser((prev) => (prev ? { ...prev, ...userData } : prev));
    return true;
  }, []);

  const refreshUserData = useCallback(async () => {
    const fresh = await authService.refreshUserData();
    if (fresh) setUser(fresh);
    return fresh;
  }, []);

  // After 2FA was turned on: reload the user and leave the forced setup screen.
  const completeTwoFactorSetup = useCallback(async () => {
    const fresh = await authService.refreshUserData();
    if (fresh) setUser(fresh);
    setTwoFactorForced(false);
    queryClient.invalidateQueries();
    return fresh;
  }, []);

  const hasPermission = useCallback(
    (permission) => authService.hasPermission(permission, user),
    [user]
  );

  const changePassword = useCallback(async (passwordData) => {
    setError(null);
    try {
      return await authService.changePassword(passwordData);
    } catch (err) {
      setError(err.message);
      throw err;
    }
  }, []);

  const requestPasswordReset = useCallback(async (email) => {
    setError(null);
    try {
      return await authService.requestPasswordReset(email);
    } catch (err) {
      setError(err.message);
      throw err;
    }
  }, []);

  const resetPassword = useCallback(async (resetData) => {
    setError(null);
    try {
      return await authService.resetPassword(resetData);
    } catch (err) {
      setError(err.message);
      throw err;
    }
  }, []);

  const twoFactorSetupRequired =
    !!user && (!!user.two_factor_setup_required || twoFactorForced);
  const passwordChangeRequired =
    !!user && (!!user.password_change_required || passwordChangeForced);

  const contextValue = useMemo(() => ({
    // State
    user,
    loading,
    isInitialized,
    error,
    isAuthenticated: !!user,
    twoFactorSetupRequired,
    passwordChangeRequired,
    // After a password change the server ends every session: sign in again.
    endSessionLocally: clearAuthState,

    // Auth actions
    login,
    loginTwoFactor,
    logout: handleLogout,
    updateUser,
    refreshUserData,
    completeTwoFactorSetup,

    // Permission utilities
    hasPermission,

    // Password management
    changePassword,
    requestPasswordReset,
    resetPassword,

    clearError: () => setError(null),
  }), [
    user,
    loading,
    isInitialized,
    error,
    twoFactorSetupRequired,
    passwordChangeRequired,
    clearAuthState,
    login,
    loginTwoFactor,
    handleLogout,
    updateUser,
    refreshUserData,
    completeTwoFactorSetup,
    hasPermission,
    changePassword,
    requestPasswordReset,
    resetPassword,
  ]);

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
};

// useAuth with derived values
export const useAuth = () => {
  const context = useAuthContext();

  const isAdmin = useMemo(() => getRoleName(context.user) === 'Administrator', [context.user]);

  const userDisplayName = useMemo(() => {
    const { user } = context;
    if (!user) return '';
    const firstName = user.first_name || '';
    const lastName = user.last_name || '';
    if (firstName && lastName) return `${firstName} ${lastName}`;
    return firstName || lastName || user.username || user.email || 'User';
  }, [context]);

  const userRole = useMemo(() => getRoleName(context.user) || 'Guest', [context.user]);

  return useMemo(() => ({
    ...context,
    isAdmin,
    userDisplayName,
    userRole,
  }), [context, isAdmin, userDisplayName, userRole]);
};

// Permission-based component wrapper
export const ProtectedComponent = ({ permission, fallback = null, children }) => {
  const { hasPermission } = useAuth();
  return hasPermission(permission) ? children : fallback;
};

// Role-based component wrapper
export const RoleProtectedComponent = ({ allowedRoles = [], fallback = null, children }) => {
  const { user } = useAuth();
  if (!user || !allowedRoles.includes(getRoleName(user))) return fallback;
  return children;
};

export default AuthContext;
