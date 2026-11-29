import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { createServer } from 'node:net';
import { setTimeout as delay } from 'node:timers/promises';
import { chromium } from 'playwright-core';

assert.ok(process.env.TEST_DATABASE_URL, 'Set TEST_DATABASE_URL to a disposable PostgreSQL database.');

async function freePort() {
  const socket = createServer().listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const { port } = socket.address();
  await new Promise(resolve => socket.close(resolve));
  return port;
}

const apiPort = await freePort();
const webPort = await freePort();
const apiOrigin = `http://127.0.0.1:${apiPort}`;
const origin = `http://127.0.0.1:${webPort}`;
const provider = 'https://accounts.example.test';
const children = [];

function start(command, args, env, cwd) {
  const child = spawn(command, args, { cwd, env: { ...process.env, ...env }, stdio: 'inherit' });
  const exited = new Promise(resolve => {
    child.once('close', resolve);
    child.once('error', resolve);
  });
  children.push({ child, exited });
}

async function ready(url) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const response = await fetch(url, { signal: AbortSignal.timeout(300) }).catch(() => null);
    if (response?.ok) return;
    await delay(100);
  }
  throw new Error(`Timed out starting ${url}`);
}

async function login(context, subject) {
  await context.route(provider + '/oauth2/authorize?*', route => {
    const params = new URL(route.request().url()).searchParams;
    assert.equal(params.get('redirect_uri'), origin + '/');
    assert.equal(params.get('code_challenge_method'), 'S256');
    return route.fulfill({ status: 302, headers: {
      location: origin + '/?code=fixture&state=' + encodeURIComponent(params.get('state')),
    } });
  });
  const token = await fetch(apiOrigin + '/__e2e/token/' + subject).then(response => response.json());
  await context.route(provider + '/oauth2/token', route => route.fulfill({
    headers: { 'Access-Control-Allow-Origin': origin }, json: token,
  }));
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(origin);
  await page.getByRole('button', { name: 'Log in', exact: true }).click();
  return { page, token: token.access_token };
}

const artifact = await mkdtemp(join(tmpdir(), 'livefolio-e2e-'));
let browser;
try {
  const build = spawn(process.execPath, ['../../node_modules/vite/bin/vite.js', 'build', '--outDir', artifact], {
    cwd: 'apps/web', stdio: 'inherit', env: { ...process.env, VITE_COGNITO_DOMAIN: provider,
      VITE_COGNITO_CLIENT_ID: 'browser-test', VITE_PORTFOLIO_DOMAIN: '' },
  });
  const [status] = await once(build, 'exit');
  assert.equal(status, 0, 'The browser test frontend build failed.');
  start(process.env.E2E_PYTHON_PATH || '.venv/bin/python', ['tests/e2e/run_api.py'], { A29_API_PORT: String(apiPort) });
  start(process.execPath, ['../../node_modules/vite/bin/vite.js', 'preview', '--host', '127.0.0.1',
    '--port', String(webPort), '--strictPort', '--outDir', artifact], {
    LIVEFOLIO_DEV_API_ORIGIN: apiOrigin,
  }, "apps/web");
  await Promise.all([ready(apiOrigin + '/health'), ready(origin)]);
  browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM_PATH });
  const owner = await browser.newContext();
  const { page } = await login(owner, 'owner');
  await page.getByLabel('Portfolio address name').fill('a29-portfolio');
  await page.getByRole('button', { name: 'Create portfolio' }).click();
  await page.getByRole('heading', { name: 'Edit your portfolio' }).waitFor();
  // First visit: Lumi introduces itself once; "Later" closes it for good in this browser.
  await page.getByRole('dialog', { name: 'Meet Lumi' }).getByRole('button', { name: 'Later' }).click();

  const address = origin + '/p/a29-portfolio';
  const publicApi = origin + '/api/public/portfolios/a29-portfolio';
  const publish = page.getByRole('button', { name: 'Publish', exact: true });
  await page.getByRole('button', { name: 'Profile', exact: true }).click();
  await page.getByLabel('Display name').fill('A29 Developer');
  await page.getByText('Could not save your draft.', { exact: false }).waitFor();
  assert.equal(await publish.isDisabled(), true);
  await page.getByRole('button', { name: 'Retry save' }).click();
  await page.getByText('Draft saved.', { exact: true }).waitFor();
  assert.equal((await fetch(publicApi)).status, 404);

  await page.getByRole('button', { name: 'Projects', exact: true }).click();
  // First visit to Projects: Lumi's demo tips open once; turn them off for the rest of the run.
  const tips = page.getByRole('dialog', { name: 'Make your live demo shine' });
  await tips.getByLabel('Don’t show these tips by themselves again').check();
  await tips.getByRole('button', { name: 'Got it' }).click();
  await page.getByRole('button', { name: 'Add project' }).click();
  await page.getByLabel('Project name').fill('Weather app');
  await page.getByLabel('Project type').selectOption('live');
  await page.getByLabel('GitHub repository', { exact: true }).fill('example/weather');
  await page.getByLabel('Branch, tag, or commit').fill('main');
  await page.getByLabel('Dockerfile path').fill('Dockerfile');
  await page.getByLabel('Container port').fill('8000');
  await page.getByLabel('Health check path').fill('/health');
  await page.getByRole('button', { name: 'Save project' }).click();
  await page.getByRole('button', { name: 'Edit Weather app' }).waitFor();
  await page.getByRole('button', { name: 'Links', exact: true }).click();
  await page.getByLabel('Contact email').fill('invalid');
  await page.getByText('Fix invalid profile or link fields before publishing.').waitFor();
  await page.getByRole('button', { name: 'Projects', exact: true }).click();
  assert.equal(await publish.isDisabled(), true);
  await page.getByRole('button', { name: 'Links', exact: true }).click();
  await page.getByLabel('Contact email').fill('owner@example.test');
  await page.waitForFunction(() => [...document.querySelectorAll('button')]
    .some(button => button.textContent === 'Publish' && !button.disabled));
  await publish.click();
  // One Publish action: the build, the static files and the version switch happen in the background.
  await page.getByRole('link', { name: 'Open public portfolio' }).waitFor({ timeout: 60000 });
  await page.getByRole('dialog', { name: 'Portfolio publication details' }).getByRole('button', { name: 'Close' }).click();
  assert.deepEqual(await fetch(apiOrigin + '/__e2e/preview-counts').then(response => response.json()),
    { builds: 1, configurationRedeploys: 0 });
  assert.equal((await fetch(apiOrigin + '/__e2e/static/a29-portfolio')).status, 200);

  // Secrets are staged, then applied by the next Publish without rebuilding the image.
  await page.getByRole('button', { name: 'Projects', exact: true }).click();
  await page.getByRole('button', { name: 'Edit Weather app' }).click();
  const environment = page.getByRole('region', { name: 'Project environment variables' });
  await environment.getByRole('button', { name: 'Add environment variable' }).click();
  await environment.getByLabel('Name', { exact: true }).fill('DEMO_API_KEY');
  await environment.getByLabel('Value', { exact: true }).fill('browser-secret-value');
  await environment.getByRole('button', { name: 'Save environment variables' }).click();
  await environment.getByText('Environment variables saved.', { exact: false }).waitFor();
  assert.equal(await environment.getByLabel('Value', { exact: true }).inputValue(), '');
  await page.getByRole('button', { name: 'Publish changes', exact: true }).click();
  await page.getByRole('dialog', { name: 'Portfolio publication details' }).getByText('Publishing your portfolio').waitFor();
  await page.getByRole('dialog', { name: 'Portfolio publication details' }).getByText('Your portfolio is published').waitFor({ timeout: 60000 });
  await page.getByRole('dialog', { name: 'Portfolio publication details' }).getByRole('button', { name: 'Close' }).click();
  assert.deepEqual(await fetch(apiOrigin + '/__e2e/preview-counts').then(response => response.json()),
    { builds: 1, configurationRedeploys: 1 });

  await page.getByRole('button', { name: 'Profile', exact: true }).click();
  await page.getByLabel('Display name').fill('Still a private draft');
  await page.getByText('Draft saved.', { exact: true }).waitFor();
  const snapshot = await fetch(publicApi).then(response => response.json());
  assert.equal(snapshot.name, 'A29 Developer');

  const outsider = await browser.newContext();
  const { page: otherPage, token: otherToken } = await login(outsider, 'other-owner');
  await otherPage.getByRole('heading', { name: 'Create your portfolio' }).waitFor();
  await otherPage.getByLabel('Portfolio address name').fill('a29-other');
  await otherPage.getByRole('button', { name: 'Create portfolio' }).click();
  await otherPage.getByRole('heading', { name: 'Edit your portfolio' }).waitFor();
  const denied = await fetch(origin + `/api/portfolio/projects/${snapshot.projects[0].id}/deployment`, {
    method: 'POST', headers: { Authorization: 'Bearer ' + otherToken },
  });
  assert.equal(denied.status, 404);

  const visitor = await browser.newContext();
  await visitor.route('https://fixturepreview.cloudfront.net/', route => route.fulfill({
    contentType: 'text/html', body: '<label>City <input></label>',
  }));
  const publicPage = await visitor.newPage();
  await publicPage.goto(address);
  await publicPage.getByRole('heading', { name: 'A29 Developer' }).waitFor();
  assert.equal(await publicPage.locator('iframe').count(), 0, 'the main page shows no demos');
  await publicPage.getByRole('link', { name: 'View live demo of Weather app' }).click();
  await publicPage.waitForURL(address + '/weather-app');
  const preview = publicPage.getByRole('main', { name: 'Weather app · A29 Developer' });
  await preview.getByRole('button', { name: 'Launch live demo' }).click();
  const city = preview.frameLocator('iframe').getByLabel('City');
  await city.fill('Beirut');
  await preview.getByRole('button', { name: 'Full screen' }).click();
  await publicPage.waitForFunction(() => Boolean(document.fullscreenElement));
  await preview.getByRole('button', { name: 'Exit full screen' }).click();
  await publicPage.waitForFunction(() => !document.fullscreenElement);
  assert.equal(await city.inputValue(), 'Beirut');
  await preview.getByRole('link', { name: 'Back to portfolio' }).click();
  await publicPage.waitForURL(address);
  await publicPage.getByRole('link', { name: 'View live demo of Weather app' }).waitFor();
  await publicPage.goBack();
  await publicPage.waitForURL(address + '/weather-app');
  await publicPage.getByRole('main', { name: 'Weather app · A29 Developer' }).waitFor();

  await page.getByRole('button', { name: 'Unpublish', exact: true }).click();
  await page.getByRole('button', { name: 'Publish', exact: true }).waitFor();
  await publicPage.reload();
  await publicPage.getByText('This portfolio is unavailable.', { exact: true }).waitFor();
  console.log('Create, edit, recover a failed save, publish, launch, owner authorization, and unpublish passed.');
} finally {
  try {
    await browser?.close();
  } finally {
    for (const { child } of children) child.kill();
    await Promise.all(children.map(({ exited }) => exited));
    await rm(artifact, { recursive: true, force: true });
  }
}
