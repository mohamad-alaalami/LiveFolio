import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fieldError, personalFields, portraitError, username } from './personalFields.js';

test('accepts valid details and optional blank fields', () => {
  const [email] = personalFields.Links;
  assert.equal(fieldError(email, 'hello@example.com'), '');
  assert.equal(fieldError(email, ''), '');
});

test('explains invalid email and text length', () => {
  const [email] = personalFields.Links;
  assert.match(fieldError(email, 'hello-example.com'), /Enter an email/);
  assert.match(fieldError(personalFields.About[0], 'a'.repeat(501)), /500 characters/);
});

test('GitHub and LinkedIn take a username and accept a pasted profile link', () => {
  const [, github, linkedin] = personalFields.Links;
  assert.equal(username('https://www.linkedin.com/in/ada-lovelace/'), 'ada-lovelace');
  assert.equal(username('github.com/ada'), 'ada');
  assert.equal(fieldError(github, github.prefix + 'ada'), '');
  assert.equal(fieldError(linkedin, 'https://linkedin.com/in/ada-lovelace'), '');
  for (const value of [github.prefix + 'ada lovelace', github.prefix + 'ada/repo', 'https://example.com/ada']) {
    assert.match(fieldError(github, value), /just your username/);
  }
});

test('validates portrait formats and sizes', () => {
  assert.equal(portraitError({ type: 'image/png', size: 100 }), '');
  assert.match(portraitError({ type: 'image/svg+xml', size: 100 }), /Choose a JPEG/);
  for (const size of [0, 5 * 1024 * 1024 + 1]) {
    assert.match(portraitError({ type: 'image/png', size }), /Up to|5 MB/);
  }
});
