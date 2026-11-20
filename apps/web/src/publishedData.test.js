import assert from 'node:assert/strict';
import test from 'node:test';
import { portfolioDataUrl, progressText } from './publishedData.js';

test('a portfolio is read from its static file when a published base is configured', () => {
  assert.equal(portfolioDataUrl('ada', '/published'), '/published/ada/site.json');
  assert.equal(portfolioDataUrl('ada', '/published/'), '/published/ada/site.json');
});

test('without a published base the page uses the API, and names are always encoded', () => {
  assert.equal(portfolioDataUrl('ada'), '/api/public/portfolios/ada');
  assert.equal(portfolioDataUrl('a/../b', '/published'), '/published/a%2F..%2Fb/site.json');
});

test('progress names the projects still building and how many are ready', () => {
  const job = { state: 'BUILDING', projects: [
    { name: 'API', state: 'READY' }, { name: 'Weather', state: 'BUILDING' }, { name: 'Chat', state: 'QUEUED' },
  ] };
  assert.equal(progressText(job),
    'Building your live projects (1 of 3 finished): Weather building, Chat queued…');
  assert.equal(progressText({ state: 'PENDING', projects: [] }), 'Preparing to publish…');
  assert.equal(progressText({ state: 'PUBLISHING', projects: [{ name: 'API', state: 'READY' }] }),
    'Publishing your portfolio…');
});

test('a failed project counts as finished so progress never stalls on it', () => {
  const job = { state: 'BUILDING', projects: [
    { name: 'API', state: 'FAILED', failure: 'No Dockerfile.' }, { name: 'Chat', state: 'BUILDING' },
  ] };
  assert.equal(progressText(job), 'Building your live projects (1 of 2 finished): Chat building…');
});
