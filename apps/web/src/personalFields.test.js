import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fieldError, personalFields, portraitError } from './personalFields.js';

test('accepts valid details and optional blank fields', () => {
  const [email, website] = personalFields.Links;
  assert.equal(fieldError(email, 'hello@example.com'), '');
  assert.equal(fieldError(website, ' https://example.com/work '), '');
  assert.equal(fieldError(website, ''), '');
});

test('explains invalid email, unsafe URLs and text length', () => {
  const [email, website] = personalFields.Links;
  assert.match(fieldError(email, 'hello-example.com'), /Enter an email/);
  for (const value of ['example.com', 'javascript:alert(1)', 'https://x:y@example.com']) {
    assert.match(fieldError(website, value), /Enter a full link/);
  }
  assert.match(fieldError(personalFields.About[0], 'a'.repeat(501)), /500 characters/);
});

test('validates portrait formats and sizes', () => {
  assert.equal(portraitError({ type: 'image/png', size: 100 }), '');
  assert.match(portraitError({ type: 'image/svg+xml', size: 100 }), /Choose a JPEG/);
  for (const size of [0, 5 * 1024 * 1024 + 1]) {
    assert.match(portraitError({ type: 'image/png', size }), /Up to|5 MB/);
  }
});
