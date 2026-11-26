import { useEffect, useRef, useState } from 'react';
import { adminSection } from './adminNavigation.js';
import { authConfig, beginAuth, finishAuth, logoutUrl } from './auth.js';
import { clearSession, readSession, saveSession, tabStorage } from './sessionStore.js';

const returnPathKey = 'livefolio.auth.admin-return';

export function useAccount(navigate: (path: string, replace?: boolean) => void) {
  // A session verified earlier in this tab survives a reload (see sessionStore.js).
  const [session, setSession] = useState<Awaited<ReturnType<typeof finishAuth>> | null>(() => readSession(tabStorage()));
  const [message, setMessage] = useState('');
  // Cognito redirects to /. Set this before the first render so the public
  // landing page does not appear while the authorization code is processed.
  const [busy, setBusy] = useState(() => {
    if (typeof window === 'undefined') return false;
    const query = new URLSearchParams(window.location.search);
    return query.has('code') || query.has('error');
  });
  const processing = useRef(false);

  function config() {
    return authConfig(import.meta.env.VITE_COGNITO_DOMAIN, import.meta.env.VITE_COGNITO_CLIENT_ID,
      window.location.origin + '/');
  }

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    if (processing.current || (!query.has('code') && !query.has('error'))) return;
    processing.current = true;
    const settings = config();
    const returnPath = sessionStorage.getItem(returnPathKey);
    sessionStorage.removeItem(returnPathKey);
    window.history.replaceState(null, '', window.location.pathname + window.location.hash);
    if (!settings) {
      setMessage('Account access is unavailable. Try again later.');
      setBusy(false);
      return;
    }
    setBusy(true);
    finishAuth(settings, query, sessionStorage, fetch)
      .then(result => {
        setSession(result);
        if (returnPath && (adminSection(returnPath) || returnPath === '/dashboard')) navigate(returnPath, true);
        else if (result.role === 'admin') navigate('/admin', true);
      }, () => {
        if (returnPath && (adminSection(returnPath) || returnPath === '/dashboard')) navigate(returnPath, true);
        setMessage('Sign-in could not be completed. Please try again.');
      })
      .finally(() => setBusy(false));
  }, []);

  // Re-check a session restored after a reload: the API decides whether it is still valid.
  useEffect(() => {
    const restored = session;
    if (!restored || processing.current) return;
    const request = new AbortController();
    fetch('/api/session', {
      headers: { Authorization: 'Bearer ' + restored.accessToken },
      cache: 'no-store',
      signal: request.signal,
    }).then(async response => {
      const verified = response.ok ? await response.json().catch(() => null) : null;
      if (request.signal.aborted) return;
      const rejected = response.status === 401 || response.status === 403 || (response.ok &&
        (verified?.subject !== restored.subject || !['developer', 'admin'].includes(verified?.role)));
      if (rejected) {
        setSession(null);
        setMessage('Your session expired. Please log in again.');
      } else if (response.ok && verified.role !== restored.role) {
        setSession({ ...restored, role: verified.role });
      }
    }, () => undefined);
    return () => request.abort();
  }, []);

  useEffect(() => {
    if (session) saveSession(tabStorage(), session);
    else clearSession(tabStorage());
  }, [session]);

  useEffect(() => {
    if (!session) return;
    const end = window.setTimeout(() => {
      setSession(null);
      setMessage('Your session expired. Please log in again.');
    }, Math.max(0, session.validUntil - Date.now()));
    return () => window.clearTimeout(end);
  }, [session]);

  async function start(action: 'login' | 'signup' | 'reset') {
    const settings = config();
    if (!settings) {
      setMessage('Account access is unavailable. Try again later.');
      return;
    }
    setBusy(true);
    try {
      const url = await beginAuth(settings, action, sessionStorage);
      const path = window.location.pathname;
      if (action === 'login' && (adminSection(path) || path === '/dashboard')) sessionStorage.setItem(returnPathKey, path);
      else sessionStorage.removeItem(returnPathKey);
      window.location.assign(url);
    } catch {
      setBusy(false);
      setMessage('Account access could not be opened. Please try again.');
    }
  }

  function logout() {
    // Clear before leaving: the sign-out page redirects straight back to the app.
    clearSession(tabStorage());
    setSession(null);
    const settings = config();
    if (settings) window.location.assign(logoutUrl(settings));
  }

  return { session, message, busy, start, logout };
}
