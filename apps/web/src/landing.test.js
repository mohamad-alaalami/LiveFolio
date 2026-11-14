import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const vite = await createServer({
  server: { middlewareMode: true, watch: null, ws: false },
  appType: 'custom',
});
after(() => vite.close());

const { App } = await vite.ssrLoadModule('/src/Landing.tsx');
const markup = renderToStaticMarkup(createElement(App));

test('public landing renders without an account or API response', () => {
  assert.match(markup, /Build a portfolio that brings your work to life/);
  assert.match(markup, /Maya Chen/);
  assert.match(markup, /Alex Rivera/);
});

test('section links point to available targets', () => {
  for (const fragment of markup.matchAll(/href="#([^"]+)"/g)) {
    assert.ok(markup.includes(`id="${fragment[1]}"`), fragment[1]);
  }
  assert.match(markup, /href="#examples"/);
  assert.match(markup, /href="#how-it-works"/);
});

test('account entry is available and does not request credentials', () => {
  assert.match(markup, /<button[^>]*>Log in<\/button>/);
  assert.match(markup, /<button[^>]*>Start now<\/button>/);
  assert.match(markup, /<button[^>]*>Reset password<\/button>/);
  assert.doesNotMatch(markup, /<input\b/);
});

test('signed-in entry shows loading before the portfolio is known', async () => {
  const { PortfolioEntry } = await vite.ssrLoadModule('/src/PortfolioEntry.tsx');
  const entry = renderToStaticMarkup(createElement(PortfolioEntry, { accessToken: 'test-token' }));
  assert.match(entry, /Loading your portfolio/);
  assert.doesNotMatch(entry, /Portfolio preview/);
});

test('builder exposes every editor section and starts with an empty preview', async () => {
  const { PortfolioBuilder } = await vite.ssrLoadModule('/src/PortfolioBuilder.tsx');
  const builder = renderToStaticMarkup(createElement(PortfolioBuilder, { subdomain: 'my-work' }));
  for (const section of ['Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template']) {
    assert.match(builder, new RegExp(`<button[^>]*>${section}</button>`));
  }
  assert.match(builder, /aria-pressed="true">Profile/);
  assert.match(builder, /id="portfolio-preview"/);
  assert.match(builder, /Add a name and bio/);
  assert.doesNotMatch(markup, /Portfolio preview/);
});
