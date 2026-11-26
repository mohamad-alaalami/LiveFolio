import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const browser = await chromium.launch({ channel: 'msedge', headless: true });
const origin = process.env.INLINE_TEST_ORIGIN || 'http://127.0.0.1:5173';
try {
  for (const mode of ['PREWARM_ALL', 'MANUAL', 'DISABLED']) {
    const context = await browser.newContext();
    const page = await context.newPage();
    let visits = 0, starts = 0;
    const sessions = new Set();
    await page.route('**/api/public/portfolios/test**', async route => {
      const path = new URL(route.request().url()).pathname;
      let body;
      if (path.endsWith('/configuration')) body = {
        activationMode: mode, autoStartProjectIds: mode === 'PREWARM_ALL' ? ['one', 'two'] : [],
      };
      else if (path.endsWith('/visit')) {
        visits++;
        // First-time CloudFront setup must wait and recover without another click.
        body = visits <= 4 ? null : {
          visitorSessionId: 'vs-' + route.request().postDataJSON().requestId.replaceAll('-', ''),
          heartbeatIntervalSeconds: 30, startupTimeoutSeconds: 180,
        };
      } else if (path.endsWith('/launch')) {
        starts++;
        sessions.add(route.request().postDataJSON().visitorSessionId);
        body = { state: 'READY', url: 'https://preview.example.test/' };
      } else if (path.endsWith('/heartbeat')) return route.fulfill({ status: 204 });
      else body = { name: 'Owner', projects: [
        { id: 'one', name: 'Project One', canLaunch: true },
        { id: 'two', name: 'Project Two', canLaunch: true },
      ] };
      return route.fulfill({ json: body });
    });
    await page.route('https://preview.example.test/**', route => route.fulfill({ body: '<h1>Running project</h1>', contentType: 'text/html' }));
    await page.goto(origin + '/p/test');
    if (mode === 'PREWARM_ALL') {
      await page.getByText('Setting up this project’s preview address.', { exact: false }).first().waitFor();
      await page.locator('iframe').nth(1).waitFor({ timeout: 20000 });
      assert.equal(await page.locator('dialog[open]').count(), 0);
      assert.equal(sessions.size, 2, 'simultaneously displayed projects need independent sessions');
      assert.equal(page.url(), origin + '/p/test');
    } else if (mode === 'MANUAL') {
      await page.getByRole('button', { name: 'Launch Project One' }).waitFor();
      assert.equal(starts, 0);
      await page.getByRole('button', { name: 'Launch Project One' }).click();
      await page.locator('iframe').waitFor({ timeout: 20000 });
    } else {
      await page.getByText('Live previews are disabled by the administrator.').first().waitFor();
      assert.equal(visits, 0);
      assert.equal(starts, 0);
    }
    await context.close();
    console.log(mode + ' passed');
  }
} finally { await browser.close(); }
