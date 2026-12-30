import type { AuthUser } from '@/types';

export type Session = {
  accessToken: string | null;
  csrfToken: string | null;
  user: AuthUser | null;
};

let current: Session = { accessToken: null, csrfToken: null, user: null };
const listeners = new Set<(session: Session) => void>();

export function getSession(): Session {
  return current;
}

export function setSession(session: Session): void {
  current = session;
  listeners.forEach((listener) => listener(current));
}

export function clearSession(): void {
  setSession({ accessToken: null, csrfToken: null, user: null });
}

export function subscribeSession(listener: (session: Session) => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
