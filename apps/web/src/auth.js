const pendingKey = 'livefolio.auth.pending';

export function authConfig(domain, clientId, redirectUri) {
  try {
    const url = new URL(domain);
    if (url.protocol !== 'https:' || url.href !== url.origin + '/' || !clientId?.trim()) return null;
    return { domain: url.origin, clientId: clientId.trim(), redirectUri };
  } catch {
    return null;
  }
}

function base64url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');
}

export async function beginAuth(config, action, storage) {
  const state = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  const endpoint = { login: '/oauth2/authorize', signup: '/signup', reset: '/forgotPassword' }[action];
  const url = new URL(endpoint, config.domain);
  url.search = new URLSearchParams({
    client_id: config.clientId, redirect_uri: config.redirectUri, response_type: 'code',
    scope: 'openid', state, code_challenge_method: 'S256',
    code_challenge: base64url(new Uint8Array(digest)),
  });
  storage.setItem(pendingKey, JSON.stringify({ state, verifier, createdAt: Date.now() }));
  return url.href;
}

export async function finishAuth(config, query, storage, request) {
  const saved = storage.getItem(pendingKey);
  storage.removeItem(pendingKey);
  const pending = JSON.parse(saved);
  if (!pending || query.getAll('state').length !== 1 || query.get('state') !== pending.state ||
      Date.now() - pending.createdAt > 15 * 60_000 ||
      query.has('error') || query.getAll('code').length !== 1 || !query.get('code')) {
    throw new Error('Could not complete sign-in.');
  }

  const exchange = await request(config.domain + '/oauth2/token', {
    method: 'POST',
    body: new URLSearchParams({
      grant_type: 'authorization_code', client_id: config.clientId,
      redirect_uri: config.redirectUri, code: query.get('code'), code_verifier: pending.verifier,
    }),
  });
  if (!exchange.ok) throw new Error('Could not complete sign-in.');
  const { access_token: accessToken, expires_in: expiresIn } = await exchange.json();
  if (typeof accessToken !== 'string' || !accessToken || !Number.isSafeInteger(expiresIn) ||
      expiresIn <= 0 || expiresIn > 86_400) throw new Error('Invalid sign-in response.');

  const validUntil = Date.now() + expiresIn * 1000;
  const response = await request('/api/session', {
    headers: { Authorization: 'Bearer ' + accessToken },
    cache: 'no-store',
  });
  if (!response.ok) throw new Error('Could not verify your session.');
  const { subject, role } = await response.json();
  if (typeof subject !== 'string' || !subject || !['developer', 'admin'].includes(role)) {
    throw new Error('Could not verify your session.');
  }
  return { subject, role, accessToken, validUntil };
}

export function logoutUrl(config) {
  const url = new URL('/logout', config.domain);
  url.search = new URLSearchParams({ client_id: config.clientId, logout_uri: config.redirectUri });
  return url.href;
}
