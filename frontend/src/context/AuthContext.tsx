import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import type { AuthUser, AuthContextType } from '../features/auth/auth.types';
import { loginUser, signupUser, getCurrentUser, logoutUser } from '../api/authApi';

const TOKEN_KEY = 'ai_office_token';
const USER_KEY = 'ai_office_user';

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));
  const [user, setUser] = useState<AuthUser | null>(() => {
    const cached = localStorage.getItem(USER_KEY);
    if (!cached) return null;
    try {
      return JSON.parse(cached);
    } catch {
      return null;
    }
  });
  const [isLoading, setIsLoading] = useState<boolean>(true);

  // Validate session on initial boot
  useEffect(() => {
    let isMounted = true;

    async function checkAuth() {
      const storedToken = localStorage.getItem(TOKEN_KEY);
      if (!storedToken) {
        if (isMounted) setIsLoading(false);
        return;
      }

      try {
        const remoteUser = await getCurrentUser(storedToken);
        if (isMounted) {
          setUser(remoteUser);
          setToken(storedToken);
          localStorage.setItem(USER_KEY, JSON.stringify(remoteUser));
        }
      } catch (err) {
        console.warn('[AuthContext] Stored session invalid or expired:', err);
        if (isMounted) {
          setToken(null);
          setUser(null);
          localStorage.removeItem(TOKEN_KEY);
          localStorage.removeItem(USER_KEY);
        }
      } finally {
        if (isMounted) setIsLoading(false);
      }
    }

    checkAuth();

    return () => {
      isMounted = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    try {
      const data = await loginUser(email, password);
      if (data.token && data.user) {
        setToken(data.token);
        setUser(data.user);
        localStorage.setItem(TOKEN_KEY, data.token);
        localStorage.setItem(USER_KEY, JSON.stringify(data.user));
        return { success: true };
      }
      return { success: false, error: 'Incomplete credentials received from server.' };
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Login failed.';
      return { success: false, error: message };
    }
  }, []);

  const signup = useCallback(async (name: string, email: string, password: string) => {
    try {
      const data = await signupUser(name, email, password);
      if (data.token && data.user) {
        setToken(data.token);
        setUser(data.user);
        localStorage.setItem(TOKEN_KEY, data.token);
        localStorage.setItem(USER_KEY, JSON.stringify(data.user));
        return { success: true };
      }
      return { success: false, error: 'Registration failed.' };
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Registration failed.';
      return { success: false, error: message };
    }
  }, []);

  const logout = useCallback(async () => {
    if (token) {
      await logoutUser(token);
    }
    setToken(null);
    setUser(null);
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }, [token]);

  const value: AuthContextType = {
    user,
    token,
    isAuthenticated: Boolean(token && user),
    isLoading,
    login,
    signup,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
