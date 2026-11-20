import assert from 'node:assert/strict';
import { test } from 'node:test';
import { safeReturnPath } from './adminNavigation.js';

test('sign-in returns only to known admin pages on this site', () => {
  assert.equal(safeReturnPath('/admin'), '/admin');
  assert.equal(safeReturnPath('/admin/'), '/admin');
  assert.equal(safeReturnPath('/admin/monitoring'), '/admin/monitoring');
});

test('anything that could leave the site or reach another page is dropped', () => {
  for (const value of ['//evil.example', '/\evil.example', 'https://evil.example/admin', '/admin/../x', '/admin/unknown',
    '/admin?next=https://evil.example', '/admin#x', '/p/ada', '/', '', null, undefined, 42, '/admin/' + 'a'.repeat(200)]) {
    assert.equal(safeReturnPath(value), null, String(value));
  }
});
