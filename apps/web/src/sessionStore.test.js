import assert from 'node:assert/strict';
import { test } from 'node:test';
import { clearSession, readSession, saveSession } from './sessionStore.js';

function memoryStorage() {
  const values = new Map();
  return {
    getItem: key => values.has(key) ? values.get(key) : null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
    size: () => values.size,
  };
}

const now = 1_800_000_000_000;
const session = { subject: 'user-1', role: 'developer', accessToken: 'token', validUntil: now + 60 * 60_000 };

test('a saved session is restored in the same tab', () => {
  const storage = memoryStorage();
  saveSession(storage, session);
  assert.deepEqual(readSession(storage, now), session);
});

test('an expired or nearly expired session is discarded', () => {
  const storage = memoryStorage();
  saveSession(storage, { ...session, validUntil: now + 5_000 });
  assert.equal(readSession(storage, now), null);
  assert.equal(storage.size(), 0);
});

test('tampered or malformed data is not trusted', () => {
  for (const value of ['not json', JSON.stringify({ ...session, role: 'owner' }),
    JSON.stringify({ ...session, accessToken: '' }), JSON.stringify({ ...session, validUntil: 'later' })]) {
    const storage = memoryStorage();
    storage.setItem('livefolio.auth.session', value);
    assert.equal(readSession(storage, now), null, value);
    assert.equal(storage.size(), 0);
  }
});

test('logging out clears the stored session', () => {
  const storage = memoryStorage();
  saveSession(storage, session);
  clearSession(storage);
  assert.equal(readSession(storage, now), null);
});

test('missing or blocked storage behaves like no session', () => {
  assert.equal(readSession(null, now), null);
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }, removeItem() { throw new Error('blocked'); } };
  assert.equal(readSession(blocked, now), null);
  assert.doesNotThrow(() => saveSession(blocked, session));
  assert.doesNotThrow(() => clearSession(blocked));
});
