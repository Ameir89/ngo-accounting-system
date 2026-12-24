// frontend/src/contexts/AuthContext.jsx - Complete Fix
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { authService, getRoleName } from '../services/auth';

const AuthContext = createContext();

export const useAuthContext = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuthContext must be used within an AuthProvider');
  }
  return context;
};

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [isInitialized, setIsInitialized] = useState(false);
  const [error, setError] = useState(null);
  
  // Use refs to prevent infinite loops
  const initializationRef = useRef(false);
  const autoLogoutCleanupRef = useRef(null);
  const refreshIntervalRef = useRef(null);

  // Simple auth check function without useCallback to avoid dependencies issues
  const checkAuth = async () => {
    if (initializationRef.current) {
      return;
    }
    initializationRef.current = true;

    try {
      setError(null);
      
      if (authService.isAuthenticated()) {
        const currentUser = authService.getCurrentUser();
        const isTokenValid = authService.isTokenValid();
        
        if (currentUser && isTokenValid) {
          try {
            const refreshedUser = await authService.refreshUserData();
            setUser(refreshedUser || currentUser);
          } catch (refreshError) {
            console.warn('Failed to refresh user data, using cached user:', refreshError);
            setUser(currentUser);
          }
        } else {
          console.warn('Invalid authentication state, clearing session');
          authService.clearSession();
          setUser(null);
        }
      } else {
        setUser(null);
      }
    } catch (error) {
      console.error('Auth check failed:', error);
      setError(error.message);
      
      if (error.response?.status === 401) {
        authService.clearSession();
      }
      setUser(null);
    } finally {
      setLoading(false);
      setIsInitialized(true);
    }
  };

  // Initialize authentication state
  useEffect(() => {
    if (!isInitialized) {
      checkAuth();
    }
  }, [isInitialized]);

  // Setup monitoring after initialization
  useEffect(() => {
    if (!isInitialized || !user) return;

    try {
      // Setup auto-logout with a simpler approach
      if (authService.setupAutoLogout) {
        autoLogoutCleanupRef.current = authService.setupAutoLogout(30);
      }

      // Setup periodic validation
      refreshIntervalRef.current = setInterval(() => {
        try {
          if (authService.isAuthenticated() && authService.isTokenValid()) {
            authService.refreshUserData().catch(error => {
              console.warn('Background refresh failed:', error);
              if (error.response?.status === 401) {
                handleLogout('token_expired');
              }
            });
          } else {
            handleLogout('token_invalid');
          }
        } catch (error) {
          console.warn('Token validation error:', error);
        }
      }, 5 * 60 * 1000);

      return () => {
        if (autoLogoutCleanupRef.current) {
          try {
            autoLogoutCleanupRef.current();
            autoLogoutCleanupRef.current = null;
          } catch (error) {
            console.warn('Error during cleanup:', error);
          }
        }
        
        if (refreshIntervalRef.current) {
          clearInterval(refreshIntervalRef.current);
          refreshIntervalRef.current = null;
        }
      };
    } catch (error) {
      console.error('Error setting up auth monitoring:', error);
      setError('Failed to setup authentication monitoring');
    }
  }, [isInitialized, user]); // Simple dependencies

  // Login function
  const login = useCallback(async (credentials) => {
    try {
      setLoading(true);
      setError(null);
      
      const { user: userData } = await authService.login(credentials);
      setUser(userData);
      
      return userData;
    } catch (error) {
      console.error('Login failed:', error);
      setError(error.message);
      setUser(null);
      throw error;
    } finally {
      setLoading(false);
    }
  }, []);

  // Logout function
  const handleLogout = useCallback(async (reason = 'user_initiated') => {
    try {
      setLoading(true);
      setError(null);
      
      // Cleanup
      if (autoLogoutCleanupRef.current) {
        try {
          autoLogoutCleanupRef.current();
          autoLogoutCleanupRef.current = null;
        } catch (error) {
          console.warn('Error during logout cleanup:', error);
        }
      }
      
      if (refreshIntervalRef.current) {
        clearInterval(refreshIntervalRef.current);
        refreshIntervalRef.current = null;
      }
      
      await authService.logout(reason);
      setUser(null);
    } catch (error) {
      console.error('Logout error:', error);
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  // Update user function
  const updateUser = useCallback((userData) => {
    try {
      const success = authService.updateUser(userData);
      if (success) {
        setUser(prevUser => ({ ...prevUser, ...userData }));
        return true;
      }
      return false;
    } catch (error) {
      console.error('Failed to update user:', error);
      setError('Failed to update user data');
      return false;
    }
  }, []);

  // Permission check function
  const hasPermission = useCallback((permission) => {
    try {
      return authService.hasPermission(permission, user);
    } catch (error) {
      console.error('Permission check error:', error);
      return false;
    }
  }, [user]);

  // Other auth functions with simple implementations
  const changePassword = useCallback(async (passwordData) => {
    try {
      setError(null);
      const result = await authService.changePassword(passwordData);
      return result;
    } catch (error) {
      console.error('Password change failed:', error);
      setError(error.message);
      throw error;
    }
  }, []);

  const requestPasswordReset = useCallback(async (email) => {
    try {
      setError(null);
      const result = await authService.requestPasswordReset(email);
      return result;
    } catch (error) {
      console.error('Password reset request failed:', error);
      setError(error.message);
      throw error;
    }
  }, []);

  const resetPassword = useCallback(async (resetData) => {
    try {
      setError(null);
      const result = await authService.resetPassword(resetData);
      return result;
    } catch (error) {
      console.error('Password reset failed:', error);
      setError(error.message);
      throw error;
    }
  }, []);

  const getSecurityEvents = useCallback((limit = 50) => {
    try {
      return authService.getSecurityEvents ? authService.getSecurityEvents(limit) : [];
    } catch (error) {
      console.error('Failed to get security events:', error);
      return [];
    }
  }, []);

  const refreshUserData = useCallback(async () => {
    try {
      setError(null);
      const refreshedUser = await authService.refreshUserData();
      if (refreshedUser) {
        setUser(refreshedUser);
        return refreshedUser;
      }
      return null;
    } catch (error) {
      console.error('Failed to refresh user data:', error);
      setError(error.message);
      
      if (error.response?.status === 401) {
        await handleLogout('auth_failed');
      }
      
      throw error;
    }
  }, [handleLogout]);

  // Memoize context value
  const contextValue = useMemo(() => ({
    // State
    user,
    loading,
    isInitialized,
    error,
    isAuthenticated: !!user,
    
    // Auth actions
    login,
    logout: handleLogout,
    updateUser,
    refreshUserData,
    
    // Permission utilities
    hasPermission,
    
    // Password management
    changePassword,
    requestPasswordReset,
    resetPassword,
    
    // Security utilities
    getSecurityEvents,
    
    // Utility functions
    clearError: () => setError(null),
  }), [
    user,
    loading,
    isInitialized,
    error,
    login,
    handleLogout,
    updateUser,
    refreshUserData,
    hasPermission,
    changePassword,
    requestPasswordReset,
    resetPassword,
    getSecurityEvents,
  ]);

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
};

// Simple useAuth hook
export const useAuth = () => {
  const context = useAuthContext();
  
  // Additional derived values with useMemo to prevent recalculation
  const isAdmin = useMemo(() => {
    return getRoleName(context.user) === 'Administrator';
  }, [context.user]);

  const userDisplayName = useMemo(() => {
    const { user } = context;
    if (!user) return '';
    
    const firstName = user.first_name || '';
    const lastName = user.last_name || '';
    
    if (firstName && lastName) {
      return `${firstName} ${lastName}`;
    } else if (firstName) {
      return firstName;
    } else if (lastName) {
      return lastName;
    } else {
      return user.username || user.email || 'User';
    }
  }, [context.user]);

  const userRole = useMemo(() => {
    return getRoleName(context.user) || 'Guest';
  }, [context.user]);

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
  
  try {
    if (!hasPermission(permission)) {
      return fallback;
    }
    
    return children;
  } catch (error) {
    console.error('ProtectedComponent error:', error);
    return fallback;
  }
};

// Role-based component wrapper
export const RoleProtectedComponent = ({ allowedRoles = [], fallback = null, children }) => {
  const { user } = useAuth();
  
  try {
    if (!user || !allowedRoles.includes(getRoleName(user))) {
      return fallback;
    }
    
    return children;
  } catch (error) {
    console.error('RoleProtectedComponent error:', error);
    return fallback;
  }
};

export default AuthContext;