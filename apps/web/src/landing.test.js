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
  assert.match(builder, /aria-pressed="true">Template/);
  assert.match(builder, /Show filled example/);
  assert.match(builder, /id="portfolio-preview"/);
  assert.match(builder, /data-empty="true"/);
  assert.doesNotMatch(builder, /Developer portfolio|Add a name and bio/);
});

test('template choices show section placement and the selected layout', async () => {
  const { TemplateSection } = await vite.ssrLoadModule('/src/PortfolioBuilder.tsx');
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const choices = renderToStaticMarkup(createElement(TemplateSection, { selected: 'split', onSelect: () => {} }));
  for (const label of ['Identity', 'Projects', 'Experience', 'Education · Skills']) {
    assert.match(choices, new RegExp(label));
  }
  assert.match(choices, /data-template="split" aria-pressed="true"/);
  assert.match(renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: { template: 'split', name: 'Sam' },
  })), /portfolio-template--split/);
  const boldChoices = renderToStaticMarkup(createElement(TemplateSection, { selected: 'bold', onSelect: () => {} }));
  assert.match(boldChoices, /data-template="bold" aria-pressed="true"/);
  const bold = renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: { template: 'bold', name: 'Sam', title: 'Developer',
      projects: [{ id: 'one', name: 'Orbit', repositoryUrl: 'javascript:alert(1)' }] },
  }));
  assert.match(bold, /portfolio-template--bold/);
  assert.match(bold, /Orbit/);
  assert.doesNotMatch(bold, /javascript:/);
});

test('portfolio template renders all populated sections with text and media', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const populated = renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: {
      name: 'Sam Example', title: 'Software Engineer', about: 'I build web apps.',
      portraitUrl: 'https://media.example.test/portrait.png', email: 'sam@example.test',
      github: 'https://github.com/example',
      education: [{ name: 'Computer Science', organization: 'AUB' }],
      experience: [{ name: 'Developer', organization: 'Studio' }],
      skills: [{ name: 'Python' }],
      projects: [{
        id: 'project-1', name: 'Orbit', description: 'A release tracker.',
        repositoryUrl: 'https://github.com/example/orbit',
        screenshotUrl: 'https://media.example.test/orbit.png',
        videoUrl: 'https://media.example.test/orbit.mp4',
      }],
    },
  }));
  for (const label of ['About', 'Projects', 'Experience', 'Education', 'Skills']) {
    assert.match(populated, new RegExp(`<h4>${label}</h4>`));
  }
  assert.ok(populated.indexOf('<h4>Projects</h4>') < populated.indexOf('<h4>Experience</h4>'));
  for (const value of ['Sam Example', 'Software Engineer', 'Computer Science', 'Python', 'Orbit', 'orbit.mp4', 'portrait.png']) {
    assert.ok(populated.includes(value), value);
  }
  assert.doesNotMatch(populated, /orbit\.png/);
  assert.match(populated, /mailto:sam%40example.test/);
});

test('template hides empty sections and omits unsafe links', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const empty = renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: {
      about: '   ', education: [{ name: ' ' }], experience: [], skills: [],
      projects: [{ id: 'empty', name: ' ' }], website: 'javascript:alert(1)',
    },
  }));
  assert.doesNotMatch(empty, /<h4>|<ul|javascript:/);
});

test('public URLs resolve the local label or the configured subdomain', async () => {
  const { publishedLabel } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  assert.equal(publishedLabel('/p/hasan', '127.0.0.1'), 'hasan');
  assert.equal(publishedLabel('/p/other', 'hasan.example.com', 'example.com'), 'hasan');
  assert.equal(publishedLabel('/', 'example.com', 'example.com'), null);
  assert.equal(publishedLabel('/', 'hasan.example.com.attacker.test', 'example.com'), null);
});

test('public routes isolate host labels and reject invalid addresses', async () => {
  const { publishedLabel, PublicPortfolio } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  assert.equal(publishedLabel('/', 'Hasan.Example.com.', 'example.com'), 'hasan');
  assert.equal(publishedLabel('/', 'malek.example.com', 'example.com'), 'malek');
  assert.equal(publishedLabel('/', 'nested.hasan.example.com', 'example.com'), '');
  assert.equal(publishedLabel('/p/hasan/other', 'example.com', 'example.com'), '');
  assert.equal(publishedLabel('/p/', 'example.com', 'example.com'), '');
  assert.equal(publishedLabel('/p/hasan/', 'localhost'), 'hasan');
  const markup = renderToStaticMarkup(createElement(PublicPortfolio, { label: '' }));
  assert.match(markup, /This portfolio is unavailable/);
  assert.doesNotMatch(markup, /Loading portfolio|Log in/);
});

test('published CV links to live demos in a separate section below it', async () => {
  const { PublishedPortfolioContent } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  const markup = renderToStaticMarkup(createElement(PublishedPortfolioContent, {
    label: 'sam', refresh: () => {},
    content: {
      name: 'Sam', about: 'Developer', experience: [{ name: 'Engineer' }],
      projects: [
        { id: 'live-1', kind: 'live', name: 'Calculator', description: 'Add numbers', canLaunch: true },
        { id: 'regular-1', kind: 'regular', name: 'Design study' },
      ],
    },
  }));
  assert.ok(markup.indexOf('<h4>Projects</h4>') < markup.indexOf('<h4>Experience</h4>'));
  assert.ok(markup.indexOf('<h4>Experience</h4>') < markup.indexOf('<h2 id="public-live-demos-title">Live demos</h2>'));
  assert.match(markup, /href="#live-demo-live-1">View live demo<\/a>/);
  assert.match(markup, /id="live-demo-live-1"/);
  assert.equal(markup.match(/Add numbers/g)?.length, 2);
  assert.equal(markup.match(/Live build:/g)?.length, 1);
  assert.equal(markup.match(/class="public-live-demo"/g)?.length, 1);
});

test('project preview shows the portfolio identity and retracts the header around the same iframe', async () => {
  const { ProjectPreviewView } = await vite.ssrLoadModule('/src/PublicProjectPreview.tsx');
  const props = {
    project: { id: 'weather', name: 'Weather app' },
    portfolioName: 'Sam Example',
    state: { state: 'READY', url: 'https://d123example.cloudfront.net/' },
  };
  const expanded = renderToStaticMarkup(createElement(ProjectPreviewView, { ...props, collapsed: false }));
  const retracted = renderToStaticMarkup(createElement(ProjectPreviewView, { ...props, collapsed: true }));
  assert.match(expanded, /aria-label="Weather app · Sam Example"/);
  assert.match(expanded, /Back to portfolio/);
  assert.match(expanded, /role="status">Ready/);
  assert.match(expanded, /aria-controls="[^"]+" aria-expanded="true">Hide header/);
  assert.match(retracted, /class="public-project-header-content" hidden=""/);
  assert.match(retracted, /aria-controls="[^"]+" aria-expanded="false">Show header/);
  const frame = /<iframe[^>]+>/;
  assert.equal(retracted.match(frame)?.[0], expanded.match(frame)?.[0]);
  assert.match(expanded, /<iframe title="Weather app"[^>]+sandbox="allow-scripts allow-forms allow-same-origin"/);
});

test('inline preview keeps the live project inside the portfolio page', async () => {
  const { ProjectPreviewView } = await vite.ssrLoadModule('/src/PublicProjectPreview.tsx');
  const markup = renderToStaticMarkup(createElement(ProjectPreviewView, {
    inline: true, project: { id: 'weather', name: 'Weather app' }, portfolioName: 'Sam',
    state: { state: 'READY', url: 'https://d123example.cloudfront.net/' },
  }));
  assert.match(markup, /class="public-project-inline"/);
  assert.match(markup, />Full screen<\/button>/);
  assert.match(markup, /allowFullScreen=""/);
  assert.match(markup, /<iframe title="Weather app"[^>]+sandbox="allow-scripts allow-forms allow-same-origin"/);
  assert.doesNotMatch(markup, /<dialog|showModal/);
});

test('preview shows real runtime states and shows the app only when ready', async () => {
  const { ProjectPreviewView } = await vite.ssrLoadModule('/src/PublicProjectPreview.tsx');
  for (const [state, role, message, canRetry] of [
    ['STARTING', 'status', 'Starting…', false],
    ['HEALTH_CHECKING', 'status', 'Checking project health…', false],
    ['STOPPED', 'alert', 'The preview has stopped.', true],
    ['FAILED', 'alert', 'Could not launch this project.', true],
    ['READY', 'alert', 'Could not launch this project.', true],
  ]) {
    const view = renderToStaticMarkup(createElement(ProjectPreviewView, {
      project: { id: 'weather', name: 'Weather app' },
      portfolioName: 'Sam Example',
      state: { state },
      collapsed: true,
    }));
    assert.ok(view.includes(`role="${role}">${message}`), state);
    assert.equal(view.includes('Try launch again'), canRetry, state);
    assert.match(view, /Back to portfolio/);
    assert.doesNotMatch(view, /<iframe|Show header|Hide header/);
  }
});

test('admin routes support direct links and match only the admin path', async () => {
  const { adminPath, adminSection, adminSections } = await vite.ssrLoadModule('/src/adminNavigation.js');
  for (const [key] of adminSections) {
    assert.equal(adminSection(adminPath(key)), key);
    assert.equal(adminSection(adminPath(key) + '/'), key);
  }
  for (const path of ['/', '/administrator', '/p/admin', '//admin']) {
    assert.equal(adminSection(path), null);
  }
  assert.equal(adminSection('/admin/unknown'), 'unknown');
});

test('admin navigation links to all sections and identifies the current page', async () => {
  const { AdminDashboard } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  const nav = renderToStaticMarkup(createElement(AdminDashboard, { section: 'settings', token: 'test' }));
  assert.match(nav, /aria-label="Admin sections"/);
  assert.match(nav, /href="\/admin">Overview/);
  for (const section of ['users', 'deployments', 'containers', 'monitoring']) {
    assert.ok(nav.includes(`href="/admin/${section}"`));
  }
  assert.match(nav, /href="\/admin\/settings" aria-current="page">Settings/);
  assert.match(nav, /Loading preview settings/);
  const missing = renderToStaticMarkup(createElement(AdminDashboard, { section: 'unknown', token: 'test' }));
  assert.match(missing, /Admin page not found/);
});

test('admin overview distinguishes zero from an unavailable runtime count', async () => {
  const { AdminSummary } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  const counts = { users: 9, publishedPortfolios: 3, runningPreviews: null, failedDeployments: 0 };
  const summary = renderToStaticMarkup(createElement(AdminSummary, {
    summary: { ...counts, recentActivity: [{
      id: 'deployment', portfolio: 'sample', project: 'Sample project', state: 'FAILED',
      createdAt: '2026-11-14T12:00:00Z',
    }] },
  }));
  assert.match(summary, /<dt>Users<\/dt><dd>9<\/dd>/);
  assert.match(summary, /<dt>Published portfolios<\/dt><dd>3<\/dd>/);
  assert.match(summary, /<dt>Running previews<\/dt><dd>Unavailable<\/dd>/);
  assert.match(summary, /<dt>Failed deployments<\/dt><dd>0<\/dd>/);
  assert.match(summary, /Sample project/);
  assert.match(summary, /sample · Failed/);
  assert.match(summary, /dateTime="2026-11-14T12:00:00Z"/);
  const empty = renderToStaticMarkup(createElement(AdminSummary, { summary: { ...counts, recentActivity: [] } }));
  assert.match(empty, /No deployments yet/);
});

test('admin container runtime displays zero, elapsed time and unavailable status distinctly', async () => {
  const { formatRuntime } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  assert.equal(formatRuntime(null), 'Unavailable');
  assert.equal(formatRuntime(0), '0s');
  assert.equal(formatRuntime(63), '1m 3s');
  assert.equal(formatRuntime(3660), '1h 1m');
});


test('preview settings show how the mode and soft limit affect automatic starts', async () => {
  const { prewarmCount } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  const settings = { prewarmProjectCount: 5, maxRunningContainersPerPortfolio: 3 };
  assert.equal(prewarmCount({ ...settings, activationMode: 'PREWARM_ALL' }), 3);
  assert.equal(prewarmCount({ ...settings, activationMode: 'PREWARM_FIRST_N' }), 3);
  assert.equal(prewarmCount({ ...settings, activationMode: 'PREWARM_FIRST_N', prewarmProjectCount: 1 }), 1);
  assert.equal(prewarmCount({ ...settings, activationMode: 'MANUAL' }), 0);
  assert.equal(prewarmCount({ ...settings, activationMode: 'DISABLED' }), 0);
});
