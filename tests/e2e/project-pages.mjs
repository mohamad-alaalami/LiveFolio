// Manual browser check of live project pages against a running frontend dev server
// (npm run dev --workspace @livefolio/web). The preview API is simulated per start setting.
import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const browser = await chromium.launch({ channel: 'msedge', headless: true });
const origin = process.env.PROJECT_PAGES_ORIGIN || 'http://127.0.0.1:5173';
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
        body = visits <= 3 ? null : {
          visitorSessionId: 'vs-' + route.request().postDataJSON().requestId.replaceAll('-', ''),
          heartbeatIntervalSeconds: 30, startupTimeoutSeconds: 180,
        };
      } else if (path.endsWith('/launch')) {
        starts++;
        sessions.add(route.request().postDataJSON().visitorSessionId);
        body = { state: 'READY', url: 'https://preview.example.test/' };
      } else if (path.endsWith('/heartbeat') || path.endsWith('/views')) return route.fulfill({ status: 204 });
      else body = { name: 'Owner', projects: [
        { id: 'one', kind: 'live', name: 'Project One', canLaunch: true },
        { id: 'two', kind: 'live', name: 'Project Two', canLaunch: true },
      ] };
      return route.fulfill({ json: body });
    });
    await page.route('https://preview.example.test/**', route => route.fulfill({ body: '<h1>Running project</h1>', contentType: 'text/html' }));

    if (mode === 'PREWARM_ALL') {
      await page.goto(origin + '/p/test');
      await page.getByRole('link', { name: 'View live demo of Project One' }).waitFor();
      assert.equal(await page.locator('iframe').count(), 0, 'the main page shows no demos');
      await page.getByRole('link', { name: 'View live demo of Project One' }).click();
      await page.waitForURL(origin + '/p/test/project-one');
      await page.getByRole('progressbar', { name: 'Starting Project One' }).waitFor();
      await page.locator('.launch-steps').getByText('Setting up the project’s address').waitFor();
      await page.frameLocator('iframe').getByRole('heading', { name: 'Running project' }).waitFor({ timeout: 30000 });
      assert.ok(visits >= 1, 'opening the main page registers the visit that prewarms projects');
      await page.goBack();
      await page.waitForURL(origin + '/p/test');
      await page.getByRole('link', { name: 'View live demo of Project Two' }).click();
      await page.frameLocator('iframe').getByRole('heading', { name: 'Running project' }).waitFor({ timeout: 30000 });
      assert.equal(sessions.size, 1, 'moving between pages keeps one visitor session');
    } else if (mode === 'MANUAL') {
      await page.goto(origin + '/p/test/project-one');
      await page.getByRole('button', { name: 'Launch live demo' }).waitFor();
      assert.equal(starts, 0);
      await page.getByRole('button', { name: 'Launch live demo' }).click();
      await page.frameLocator('iframe').getByRole('heading', { name: 'Running project' }).waitFor({ timeout: 30000 });
      await page.getByRole('link', { name: 'Back to portfolio' }).click();
      await page.waitForURL(origin + '/p/test');
    } else {
      await page.goto(origin + '/p/test/project-one');
      await page.getByRole('heading', { name: 'Live demos are paused' }).waitFor();
      await page.goto(origin + '/p/test/no-such-project');
      await page.getByRole('heading', { name: 'This project isn’t here' }).waitFor();
      assert.equal(visits, 0);
      assert.equal(starts, 0);
    }
    await context.close();
    console.log(mode + ' passed');
  }
} finally { await browser.close(); }
