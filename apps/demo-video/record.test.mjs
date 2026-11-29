import { test } from 'node:test';
import assert from 'node:assert/strict';
import { sameOrigin, safeText, subtitle, failedMajority } from './record.mjs';

test('browser requests cannot leave the preview origin', () => {
  const origin = 'https://abc.cloudfront.net';
  assert.ok(sameOrigin(origin+'/tasks', origin));
  for (const url of ['http://169.254.170.2/v2/credentials', 'http://127.0.0.1/', 'https://abc.cloudfront.net.attacker.test/',
    'https://abc.cloudfront.net:444/', 'data:text/html,hello', 'javascript:alert(1)', 'https://example.com']) assert.equal(sameOrigin(url, origin), false);
});
test('credentials never appear in scout text or caption text', () => {
  assert.equal(safeText('Welcome demo@example.test. Password abc123.', { username: 'demo@example.test', password: 'abc123' }), 'Welcome [hidden]. Password [hidden].');
});
test('captions cannot inject ASS formatting', () => {
  assert.equal(subtitle('{\\pos(1,2)}hello\n<b>world</b>'), 'pos(1,2)hello bworld/b');
});
test('exactly half failed still produces a video', () => {
  assert.equal(failedMajority(2, 4), false);
  assert.equal(failedMajority(3, 4), true);
});
