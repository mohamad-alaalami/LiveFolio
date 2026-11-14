import { useEffect, useRef, useState } from 'react';
import { authConfig, beginAuth, finishAuth, logoutUrl } from './auth.js';

export function useAccount() {
  const [session, setSession] = useState<Awaited<ReturnType<typeof finishAuth>> | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const processing = useRef(false);

  function config() {
    return authConfig(import.meta.env.VITE_COGNITO_DOMAIN, import.meta.env.VITE_COGNITO_CLIENT_ID,
      window.location.origin + window.location.pathname);
  }

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    if (processing.current || (!query.has('code') && !query.has('error'))) return;
    processing.current = true;
    const settings = config();
    window.history.replaceState(null, '', window.location.pathname + window.location.hash);
    if (!settings) {
      setMessage('Account access is unavailable. Try again later.');
      return;
    }
    setBusy(true);
    finishAuth(settings, query, sessionStorage, fetch)
      .then(setSession, () => setMessage('Sign-in could not be completed. Please try again.'))
      .finally(() => setBusy(false));
  }, []);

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
      window.location.assign(await beginAuth(settings, action, sessionStorage));
    } catch {
      setBusy(false);
      setMessage('Account access could not be opened. Please try again.');
    }
  }

  function logout() {
    setSession(null);
    const settings = config();
    if (settings) window.location.assign(logoutUrl(settings));
  }

  return { session, message, busy, start, logout };
}
