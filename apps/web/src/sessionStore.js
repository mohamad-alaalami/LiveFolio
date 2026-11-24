// Keeps the verified session for the current browser tab so a reload does not
// sign the user out. sessionStorage is scoped to one tab and is cleared when
// the tab closes; the session is also cleared on logout and on expiry, and a
// restored session is re-checked with the API before it is trusted further.
const sessionKey = 'livefolio.auth.session';
const roles = ['developer', 'admin'];
// Do not restore a token that is about to expire.
const minimumRemaining = 10_000;

export function tabStorage() {
  try {
    return typeof window === 'undefined' ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

export function readSession(storage, now = Date.now()) {
  if (!storage) return null;
  try {
    const value = JSON.parse(storage.getItem(sessionKey) ?? 'null');
    if (value && typeof value.subject === 'string' && value.subject && roles.includes(value.role) &&
        typeof value.accessToken === 'string' && value.accessToken &&
        Number.isSafeInteger(value.validUntil) && value.validUntil - now > minimumRemaining) {
      return { subject: value.subject, role: value.role, accessToken: value.accessToken, validUntil: value.validUntil };
    }
  } catch {
    // Unreadable data is treated as no session.
  }
  clearSession(storage);
  return null;
}

export function saveSession(storage, session) {
  try {
    storage?.setItem(sessionKey, JSON.stringify({
      subject: session.subject, role: session.role, accessToken: session.accessToken, validUntil: session.validUntil,
    }));
  } catch {
    // Storage can be full or blocked; the session then lasts until reload, as before.
  }
}

export function clearSession(storage) {
  try {
    storage?.removeItem(sessionKey);
  } catch {
    // Nothing to clear.
  }
}
