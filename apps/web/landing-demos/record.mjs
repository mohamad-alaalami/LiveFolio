// Films the three landing page videos from the real templates and project page.
//   npm run record:landing --workspace @livefolio/web
// Needs ffmpeg (FFMPEG_PATH or on PATH) and a Chromium-based browser (E2E_CHROMIUM_PATH,
// or Playwright's own). Writes public/landing/<person>.{mp4,jpg}; commit those. MP4 (H.264)
// only: every current browser plays it, and the VP9 WebM this produced failed to decode.
import { execFileSync } from 'node:child_process';
import { mkdir, rm, stat, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, '..');
const out = join(here, 'out');            // working files, gitignored
const published = join(web, 'public', 'landing');
const ffmpeg = process.env.FFMPEG_PATH || 'ffmpeg';
const viewport = { width: 960, height: 720 };
const finalWidth = 1200;
const only = process.argv.slice(2);       // e.g. `node record.mjs joe` films only Joe

// Screencast JPEGs are full-range colour; convert to the standard range every player expects.
const video = width => `fps=30,scale=${width}:-2:flags=lanczos:out_range=tv,format=yuv420p`;
const h264 = ['-c:v', 'libx264', '-crf', '23', '-preset', 'slow', '-pix_fmt', 'yuv420p', '-color_range', 'tv', '-movflags', '+faststart', '-an'];
const encode = (args) => execFileSync(ffmpeg, ['-y', '-loglevel', 'error', ...args], { stdio: 'inherit' });

await rm(out, { recursive: true, force: true });
await mkdir(out, { recursive: true });
await mkdir(published, { recursive: true });

const server = await createServer({ root: web, logLevel: 'error', server: { port: 5199, strictPort: false } });
await server.listen();
const origin = server.resolvedUrls.local[0].replace(/\/$/, '');
const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM_PATH || undefined });

// Films one page at twice its CSS size by capturing the browser's own frames (Chrome
// screencast) once the page is ready, then lists them with their real timings for ffmpeg.
async function film(name, url, size, scene) {
  const dir = join(out, 'frames-' + name);
  await mkdir(dir, { recursive: true });
  const context = await browser.newContext({ viewport: size, deviceScaleFactor: 2 });
  const page = await context.newPage();
  await page.goto(origin + url);
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await delay(400);
  const frames = [];
  const writes = [];
  const session = await context.newCDPSession(page);
  session.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const file = join(dir, String(frames.length).padStart(5, '0') + '.jpg');
    frames.push({ file, at: metadata.timestamp });
    writes.push(writeFile(file, Buffer.from(data, 'base64')));
    void session.send('Page.screencastFrameAck', { sessionId }).catch(() => undefined);
  });
  await session.send('Page.startScreencast', { format: 'jpeg', quality: 90, everyNthFrame: 2, maxWidth: size.width * 2, maxHeight: size.height * 2 });
  await scene(page);
  await session.send('Page.stopScreencast');
  await context.close();
  await Promise.all(writes);
  // Chrome sends a frame only when something changes: each one lasts until the next.
  const path = file => file.replaceAll('\\', '/');
  const list = frames.flatMap((frame, index) => [
    `file '${path(frame.file)}'`,
    `duration ${((frames[index + 1]?.at ?? frame.at + .4) - frame.at).toFixed(4)}`,
  ]);
  list.push(`file '${path(frames.at(-1).file)}'`);
  const listFile = join(dir, 'frames.txt');
  await writeFile(listFile, list.join('\n'));
  return ['-f', 'concat', '-safe', '0', '-i', listFile];
}

// The drawn pointer glides to an element, presses, and the real click follows.
function pointer(page) {
  let at = { x: viewport.width * .62, y: viewport.height * .55 };
  const move = async (x, y, ms = 650) => {
    await page.evaluate(([x, y, ms]) => window.recCursor.move(x, y, ms), [x, y, ms]);
    await delay(ms);
    await page.mouse.move(x, y);
    at = { x, y };
  };
  return {
    show: () => move(at.x, at.y, 0),
    async click(locator, ms) {
      const box = await locator.boundingBox();
      await move(box.x + box.width / 2, box.y + box.height / 2, ms);
      await delay(120);
      await page.evaluate(() => window.recCursor.press());
      await page.mouse.click(at.x, at.y);
    },
  };
}

async function scrollTo(page, selector, ms = 1100, block = 'center') {
  await page.evaluate(([selector, block]) => document.querySelector(selector).scrollIntoView({ behavior: 'smooth', block }), [selector, block]);
  await delay(ms);
}

// A live project opened the way visitors do: View live demo, Launch, then real actions.
async function liveShot(page, { projectSelector, act }) {
  const cursor = pointer(page);
  await delay(700);
  await cursor.show();
  await scrollTo(page, projectSelector);
  await delay(150);
  await cursor.click(page.locator(`${projectSelector} .public-demo-jump`));
  await delay(700);
  await cursor.click(page.getByRole('button', { name: 'Launch live demo' }));
  await page.waitForSelector('html[data-scene="live"]');
  const app = page.frameLocator('iframe');
  await app.locator('body').waitFor();
  await delay(700);
  await act(page, app, cursor);
  await delay(1000);
}

const shots = {
  // Joe: no project page. Taskline runs in a window inside his portfolio, and the pointer
  // only works the app in that window.
  joe: () => film('joe', '/landing-demos/record.html?person=joe', viewport, async page => {
    const cursor = pointer(page);
    await delay(900);
    await scrollTo(page, '.bold-project-list li:first-child', 1300, 'start');
    const app = page.frameLocator('.rec-live iframe');
    await app.locator('body').waitFor();
    await cursor.show();
    await delay(300);
    await cursor.click(app.getByRole('button', { name: '+ Add task' }));
    // Typed inside the page: a Playwright keystroke per letter is too slow while filming.
    await app.locator('input').evaluate(input => new Promise(done => {
      const text = 'Write release notes';
      let typed = 0;
      const timer = setInterval(() => {
        input.value = text.slice(0, ++typed);
        if (typed < text.length) return;
        clearInterval(timer);
        setTimeout(() => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' })); done(); }, 250);
      }, 55);
    }));
    await delay(500);
    await cursor.click(app.locator('[data-task="Write release notes"] .move'));
    await delay(800);
    await cursor.click(app.locator('[data-task="Dark mode for the board"] .move'), 700);
    await delay(1200);
  }),
  omar: () => film('omar', '/landing-demos/record.html?person=omar', viewport, page => liveShot(page, {
    projectSelector: '.tpl-console-projects li:first-child',
    async act(page, app, cursor) {
      await delay(400);
      await cursor.click(app.locator('[data-run="1"]'));
      await delay(1900);
    },
  })),
  // Rami's project isn't live: no pointer, the page scrolls to his demo video playing.
  rami: () => film('rami', '/landing-demos/record.html?person=rami', viewport, async page => {
    const video = page.locator('.tpl-showcase-featured video');
    await video.evaluate(element => { element.muted = true; element.controls = false; });
    await delay(1000);
    await scrollTo(page, '.tpl-showcase-featured', 1200);
    await video.evaluate(element => element.play());
    await delay(6500);
  }),
};

try {
  // Stills of the live apps become their project screenshots.
  const still = await browser.newPage({ viewport: { width: 1200, height: 760 }, deviceScaleFactor: 1 });
  for (const app of ['taskline', 'beacon']) {
    await still.goto(`${origin}/landing-demos/apps/${app}.html`);
    await delay(300);
    await still.screenshot({ path: join(out, app + '.png') });
  }
  await still.close();

  // Rami's Hue demo video, the clip his portfolio plays.
  if (!only.length || only.includes('rami')) {
    const hue = await film('hue', '/landing-demos/apps/hue.html?play', { width: 1200, height: 760 }, () => delay(7000));
    encode([...hue, '-vf', video(1200), ...h264, join(out, 'hue.mp4')]);
  }

  for (const [name, shot] of Object.entries(shots).filter(([name]) => !only.length || only.includes(name))) {
    const input = await shot();
    const target = join(published, name);
    encode([...input, '-vf', video(finalWidth), ...h264, target + '.mp4']);
    encode([...input, '-vf', video(finalWidth), '-frames:v', '1', '-q:v', '3', target + '.jpg']);
    const sizes = await Promise.all(['mp4', 'jpg'].map(async ext => `${ext} ${Math.round((await stat(`${target}.${ext}`)).size / 1024)} KB`));
    console.log(`${name}: ${sizes.join(', ')}`);
  }
} finally {
  await browser.close();
  await server.close();
}
