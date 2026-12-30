'use client';

import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';

import {
  authApi,
  configureRefresh,
  refreshAuthSession,
} from '@/lib/api';
import { clearSession, getSession, subscribeSession, type Session } from '@/lib/session';
import type { LoginRequest, RegisterRequest, AuthUser } from '@/types';

type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated';

type AuthContextValue = {
  status: AuthStatus;
  user: AuthUser | null;
  login: (input: LoginRequest) => Promise<void>;
  register: (input: RegisterRequest) => Promise<void>;
  logout: (options?: { allDevices?: boolean }) => Promise<void>;
  refresh: () => Promise<boolean>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSessionState] = useState<Session>(() => getSession());
  const [status, setStatus] = useState<AuthStatus>('loading');
  const refreshPromise = useRef<Promise<boolean> | null>(null);

  const refresh = useCallback(async (): Promise<boolean> => {
    if (refreshPromise.current) return refreshPromise.current;
    const pending = (async () => {
      try {
        const result = await refreshAuthSession();
        setStatus(result ? 'authenticated' : 'unauthenticated');
        return Boolean(result);
      } catch {
        clearSession();
        setStatus('unauthenticated');
        return false;
      } finally {
        refreshPromise.current = null;
      }
    })();
    refreshPromise.current = pending;
    return pending;
  }, []);

  useEffect(() => {
    configureRefresh(refresh);
    const unsubscribe = subscribeSession(setSessionState);
    void refresh();
    return () => {
      configureRefresh(null);
      unsubscribe();
    };
  }, [refresh]);

  const login = useCallback(async (input: LoginRequest) => {
    await authApi.login(input);
    setStatus('authenticated');
  }, []);

  const register = useCallback(async (input: RegisterRequest) => {
    await authApi.register(input);
    setStatus('authenticated');
  }, []);

  const logout = useCallback(async (options?: { allDevices?: boolean }) => {
    try {
      if (options?.allDevices) {
        await authApi.logoutAll();
      } else {
        await authApi.logout();
      }
    } finally {
      clearSession();
      setStatus('unauthenticated');
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{ status, user: session.user, login, register, logout, refresh }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return context;
}
