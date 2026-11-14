import assert from 'node:assert/strict';
import test from 'node:test';
import { checkHealth } from './health.js';

test('accepts a healthy API response using the shared route', async () => {
  await checkHealth(async (url, options) => {
    assert.equal(url, '/health');
    assert.equal(options.method, 'GET');
    return Response.json({ status: 'ok' });
  });
});

test('rejects a failed health request', async () => {
  await assert.rejects(
    checkHealth(async () => new Response(null, { status: 503 })),
    /Health request failed/,
  );
});

test('rejects an invalid health response', async () => {
  await assert.rejects(
    checkHealth(async () => Response.json({ status: 'unknown' })),
    /Invalid health response/,
  );
});
