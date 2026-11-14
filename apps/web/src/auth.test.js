import assert from 'node:assert/strict';
import { test } from 'node:test';
import { authConfig, beginAuth, finishAuth, logoutUrl } from './auth.js';

const config = authConfig('https://accounts.example.test', 'web-client', 'http://localhost:5173/');
function sessionStorage() {
  const entries = new Map();
  return {
    setItem: (key, value) => entries.set(key, value),
    getItem: key => entries.get(key) ?? null,
    removeItem: key => entries.delete(key),
  };
}

test('account configuration requires an HTTPS origin and a client ID', () => {
  assert.equal(authConfig('http://accounts.example.test', 'client', config.redirectUri), null);
  assert.equal(authConfig('https://accounts.example.test/path', 'client', config.redirectUri), null);
  assert.equal(authConfig(config.domain, '', config.redirectUri), null);
});

test('login, signup and password reset open Cognito with state and PKCE', async () => {
  for (const [action, path] of [
    ['login', '/oauth2/authorize'], ['signup', '/signup'], ['reset', '/forgotPassword'],
  ]) {
    const url = new URL(await beginAuth(config, action, sessionStorage()));
    assert.equal(url.origin, config.domain);
    assert.equal(url.pathname, path);
    assert.equal(url.searchParams.get('redirect_uri'), config.redirectUri);
    assert.equal(url.searchParams.get('code_challenge_method'), 'S256');
    assert.match(url.searchParams.get('code_challenge'), /^[\w-]{43}$/);
    assert.match(url.searchParams.get('state'), /^[\w-]{43}$/);
    assert.equal(url.searchParams.has('code_verifier'), false);
  }
});

test('callback exchanges the code and uses the role verified by FastAPI', async () => {
  const storage = sessionStorage();
  const url = new URL(await beginAuth(config, 'login', storage));
  const query = new URLSearchParams({ code: 'one-time-code', state: url.searchParams.get('state') });
  const calls = [];
  const session = await finishAuth(config, query, storage, async (path, options) => {
    calls.push(path);
    if (path.endsWith('/oauth2/token')) {
      assert.equal(options.body.get('code'), 'one-time-code');
      const verifier = options.body.get('code_verifier');
      const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
      assert.equal(Buffer.from(digest).toString('base64url'), url.searchParams.get('code_challenge'));
      return Response.json({ access_token: 'access-token', expires_in: 300 });
    }
    assert.equal(options.headers.Authorization, 'Bearer access-token');
    return Response.json({ subject: 'test-user', role: 'developer' });
  });
  assert.deepEqual(calls, [config.domain + '/oauth2/token', '/api/session']);
  assert.equal(session.role, 'developer');
  assert.ok(session.validUntil > Date.now());
  await assert.rejects(finishAuth(config, query, storage, assert.fail));
});

test('mismatched state and rejected sign-in leave no session', async () => {
  const storage = sessionStorage();
  const url = new URL(await beginAuth(config, 'login', storage));
  await assert.rejects(finishAuth(config, new URLSearchParams({ state: 'wrong', code: 'code' }),
    storage, assert.fail));
  const retry = new URL(await beginAuth(config, 'login', storage));
  assert.notEqual(retry.searchParams.get('state'), url.searchParams.get('state'));
  const query = new URLSearchParams({ state: retry.searchParams.get('state'), code: 'code' });
  await assert.rejects(finishAuth(config, query, storage, async () => new Response(null, { status: 400 })));
});

test('logout returns to the configured site', () => {
  const url = new URL(logoutUrl(config));
  assert.equal(url.pathname, '/logout');
  assert.equal(url.searchParams.get('logout_uri'), config.redirectUri);
});
