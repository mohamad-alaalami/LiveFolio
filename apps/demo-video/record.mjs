import { chromium } from 'playwright-core';
import { execFileSync } from 'node:child_process';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

export function sameOrigin(url, origin) {
  try { return new URL(url).origin === origin && ['http:', 'https:'].includes(new URL(url).protocol); } catch { return false; }
}
export function safeText(text, login = {}) {
  for (const secret of Object.values(login).filter(Boolean)) text = text.replace(new RegExp(secret.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'), '[hidden]');
  return text;
}
export function subtitle(text) {
  return text.replace(/[\\{}<>\r]/g, '').replaceAll('\n', ' ');
}
export function failedMajority(skipped, total) { return skipped > total / 2; }
const ffmpeg = args => execFileSync(process.env.FFMPEG_PATH || 'ffmpeg', ['-y', '-loglevel', 'error', ...args], { timeout: 120000, stdio: 'pipe' });
const codec = ['-c:v', 'libx264', '-preset', 'fast', '-crf', '23', '-pix_fmt', 'yuv420p', '-color_range', 'tv', '-r', '30'];
const timestamp = seconds => new Date(Math.round(seconds * 1000)).toISOString().slice(11, 23).replace('.', ',');

export async function record(manifest, login = {}, out = '/tmp/demo-video') {
  await mkdir(out, { recursive: true });
  const origin = new URL(manifest.previewUrl).origin;
  if (!origin.startsWith('https://') && !(manifest.local && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin))) throw new Error('Invalid demo origin');
  const upload = async (name, data) => {
    await writeFile(join(out, name), data);
    if (manifest.uploads?.[name]) {
      const response = await fetch(manifest.uploads[name], { method: 'PUT', body: data, signal: AbortSignal.timeout(30000) });
      if (!response.ok) throw new Error('Could not save recording');
    }
  };
  const json = (name, data) => upload(name, Buffer.from(JSON.stringify(data)));
  const progress = (label, step = 0, total = 1) => json('progress.json', { label, step, total });
  let heartbeatFailed = false;
  const pulse = async () => {
    if (!manifest.heartbeatUrl) return;
    try { if (!(await fetch(manifest.heartbeatUrl, { signal: AbortSignal.timeout(10000) })).ok) heartbeatFailed = true; }
    catch { heartbeatFailed = true; }
  };
  await pulse();
  const timer = setInterval(() => void pulse(), 15000);
  // The browser receives no worker environment or AWS credential endpoints.
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM_PATH || undefined,
    env: { PATH: process.env.PATH, HOME: '/tmp', LANG: 'C.UTF-8' } });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, serviceWorkers: 'block', acceptDownloads: false });
    await context.route('**/*', route => sameOrigin(route.request().url(), origin) ? route.continue() : route.abort());
    await context.routeWebSocket('**/*', socket => socket.close());
    const page = await context.newPage();
    context.on('page', popup => { if (popup !== page) void popup.close(); });
    page.on('framenavigated', frame => {
      if (frame === page.mainFrame() && !sameOrigin(frame.url(), origin)) void page.close();
    });
    page.setDefaultTimeout(10000);
    // Install before the app's scripts: login fields remain hidden across navigation.
    await context.addInitScript(({ secrets }) => {
      const hide = () => {
        if (!document.documentElement) return;
        if (!document.getElementById('lf-login-mask')) {
          const style = document.createElement('style'); style.id = 'lf-login-mask';
          style.textContent = 'input[type=password],input[autocomplete=username],input[type=email],[data-lf-private]{filter:blur(8px)!important}';
          document.documentElement.append(style);
        }
        for (const input of document.querySelectorAll('input')) {
          if (input.type === 'password' || secrets.includes(input.value)) input.setAttribute('data-lf-private', '');
        }
        const walker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT);
        for (let node; (node = walker.nextNode());) {
          if (['SCRIPT', 'STYLE'].includes(node.parentElement?.tagName)) continue;
          let text = node.textContent;
          for (const secret of secrets) text = text.split(secret).join('[hidden]');
          if (text !== node.textContent) node.textContent = text;
        }
      };
      new MutationObserver(hide).observe(document, { childList: true, subtree: true, characterData: true });
      document.addEventListener('input', hide, true);
    }, { secrets: Object.values(login).filter(Boolean) });
    await page.goto(manifest.previewUrl, { waitUntil: 'domcontentloaded' });
    const signIn = async () => {
      if (!login.username || !login.password) throw new Error('No demo login is saved.');
      const password = page.locator('input[type=password]').first();
      const username = page.locator('input[autocomplete=username],input[type=email],input[name*=user i],input[type=text]').first();
      await username.evaluate(el => el.setAttribute('data-lf-private', ''));
      await password.evaluate(el => el.setAttribute('data-lf-private', ''));
      await username.fill(login.username); await password.fill(login.password);
      await password.press('Enter');
      await password.waitFor({ state: 'hidden' });
    };
    if (manifest.mode === 'scout') {
      await progress('Looking around');
      const collect = () => page.evaluate(() => {
        const elements = [];
        for (const element of document.querySelectorAll('button,a,input,textarea,select,[role]')) {
          if (!element.getBoundingClientRect().width || !element.getBoundingClientRect().height) continue;
          const tag = element.tagName.toLowerCase();
          const role = element.getAttribute('role') || ({ button: 'button', a: 'link', textarea: 'textbox', select: 'combobox' })[tag]
            || (['checkbox', 'radio'].includes(element.type) ? element.type : 'textbox');
          const labels = [...(element.labels || [])].map(e => e.textContent).join(' ');
          const namedBy = (element.getAttribute('aria-labelledby') || '').split(' ').map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
          const name = (element.getAttribute('aria-label') || namedBy || labels || (tag === 'input' ? element.getAttribute('title') : element.textContent) || '').trim().slice(0, 180);
          if (name && ['button','link','textbox','checkbox','radio','combobox','tab'].includes(role) && element.type !== 'password') elements.push({ role, name, tag, type: element.type || '', page: location.pathname });
          if (elements.length === 60) break;
        }
        return { elements, headings: [...document.querySelectorAll('h1,h2,h3')].map(e => e.textContent.slice(0, 200)).slice(0, 20),
          paths: [...document.querySelectorAll('a[href]')].map(a => new URL(a.href)).filter(u => u.origin === location.origin).map(u => u.pathname).slice(0, 30) };
      });
      let scout = await collect(), loggedIn = false;
      await upload('scout-start.png', await page.screenshot());
      if (await page.locator('input[type=password]').count() && login.username && login.password) {
        try {
          await signIn(); loggedIn = true;
          const next = await collect();
          scout = { elements: [...scout.elements, ...next.elements].slice(0, 60),
            headings: [...scout.headings, ...next.headings].slice(0, 30), paths: [...new Set([...scout.paths, ...next.paths])] };
        } catch { /* The review can still describe the login screen. */ }
      }
      await json('scout.json', JSON.parse(safeText(JSON.stringify({ ...scout, loggedIn }), login)));
      await upload('scout.png', await page.screenshot());
      return;
    }
    const plan = manifest.plan;
    if (!plan?.steps?.length || plan.steps.length > 6) throw new Error('Invalid plan');
    const audio = manifest.audio;
    if (audio.length !== plan.steps.length + 2) throw new Error('Missing audio');
    for (let i = 0; i < audio.length; i++) {
      const response = await fetch(audio[i].url, { signal: AbortSignal.timeout(30000) });
      if (!response.ok) throw new Error('Missing audio');
      await writeFile(join(out, `audio-${i}.pcm`), Buffer.from(await response.arrayBuffer()));
    }
    const clips = [], skipped = [], captions = [];
    let elapsed = 0;
    async function capture(filmedPage, index, duration, act, fixed = false) {
      const frames = [], writes = [];
      const session = await filmedPage.context().newCDPSession(filmedPage);
      const started = Date.now();
      const initial = `frame-${index}-0.jpg`;
      await writeFile(join(out, initial), await filmedPage.screenshot({ type: 'jpeg' }));
      frames.push({ file: initial, at: 0 });
      session.on('Page.screencastFrame', ({ data, sessionId }) => {
        const file = `frame-${index}-${frames.length}.jpg`;
        frames.push({ file, at: (Date.now() - started) / 1000 });
        writes.push(writeFile(join(out, file), Buffer.from(data, 'base64')));
        void session.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
      });
      await session.send('Page.startScreencast', { format: 'jpeg', quality: 85, everyNthFrame: 1 });
      try { await act(); await delay(Math.max(0, duration * 1000 - (Date.now() - started))); }
      finally { await session.send('Page.stopScreencast'); await session.detach(); await Promise.all(writes); }
      const actual = fixed ? duration : Math.max(duration, (Date.now() - started) / 1000);
      if (elapsed + actual > 60) throw new Error('The video would run over one minute.');
      const listing = frames.flatMap((f, i) => [`file '${f.file}'`, `duration ${Math.max(.001, (frames[i+1]?.at ?? actual) - f.at)}`]);
      listing.push(`file '${frames.at(-1).file}'`);
      const list = join(out, `frames-${index}.txt`); await writeFile(list, listing.join('\n'));
      const clip = `clip-${index}.mp4`;
      ffmpeg(['-f','concat','-safe','0','-i',list,'-f','s16le','-ar','16000','-ac','1','-i',join(out,`audio-${index}.pcm`),
        '-vf','fps=30,scale=1280:720:out_range=tv,format=yuv420p','-af','apad', ...codec,'-c:a','aac','-b:a','128k','-t',String(actual),join(out,clip)]);
      captions.push(`${captions.length+1}\n${timestamp(elapsed)} --> ${timestamp(elapsed+actual)}\n${subtitle(safeText(audio[index].text, login))}\n`);
      elapsed += actual; clips.push(clip);
    }
    async function card(index, seconds, title, line) {
      // Local HTML is never served to the untrusted app.
      const cardContext = await browser.newContext({ viewport: { width: 1280, height: 720 } });
      const cardPage = await cardContext.newPage();
      await cardPage.setContent('<html><body><h1></h1><p></p></body></html>');
      await cardPage.evaluate(({ title, line, accent }) => {
        const rgb = accent.slice(1).match(/../g).map(s => parseInt(s, 16));
        const color = rgb[0]*.299 + rgb[1]*.587 + rgb[2]*.114 > 150 ? '#111827' : 'white';
        document.body.style.cssText = `margin:0;padding:60px;box-sizing:border-box;height:720px;display:flex;flex-direction:column;align-items:center;justify-content:center;font:32px "Noto Sans",sans-serif;text-align:center;color:${color};background:${accent}`;
        document.querySelector('h1').textContent = title; document.querySelector('p').textContent = line;
      }, { title, line, accent: /^#[0-9a-f]{6}$/i.test(manifest.intro.accent) ? manifest.intro.accent : '#2448a6' });
      await capture(cardPage, index, seconds, async () => {}, true);
      await cardContext.close();
    }
    await card(0, 2, manifest.intro.projectName, manifest.intro.ownerName);
    await page.goto(manifest.previewUrl, { waitUntil: 'domcontentloaded' });
    for (let i = 0; i < plan.steps.length; i++) {
      if (heartbeatFailed) throw new Error('The demo session ended.');
      const step = plan.steps[i];
      await progress(`Filming step ${i+1} of ${plan.steps.length}`, i+1, plan.steps.length);
      try {
        const hold = Math.max(audio[i+1].duration + .5, plan.steps.length >= 4 ? 40 / plan.steps.length : 0);
        await capture(page, i+1, hold, async () => {
          if (step.action === 'login') return signIn();
          if (step.action === 'scroll') return page.evaluate(() => window.scrollBy({ top: 420, behavior: 'smooth' }));
          if (step.action === 'goto') {
            const url = new URL(step.path, origin);
            if (!sameOrigin(url.href, origin)) throw new Error('Outside the demo');
            return page.goto(url.href, { waitUntil: 'domcontentloaded' });
          }
          const target = page.getByRole(step.target.role, { name: step.target.name, exact: true });
          await target.scrollIntoViewIfNeeded();
          const box = await target.boundingBox();
          if (!box) throw new Error('Control not visible');
          await page.evaluate(({ x, y }) => {
            let pointer = document.getElementById('lf-pointer');
            if (!pointer) {
              // A classic arrow cursor, built with DOM calls (no innerHTML) so strict apps still show it.
              pointer = document.createElement('div'); pointer.id = 'lf-pointer';
              pointer.style.cssText = 'position:fixed;left:640px;top:360px;width:30px;height:30px;margin:-3px 0 0 -5px;z-index:2147483647;pointer-events:none;transition:left .5s ease,top .5s ease;filter:drop-shadow(0 2px 3px rgba(0,0,0,.45));';
              const ns = 'http://www.w3.org/2000/svg';
              const svg = document.createElementNS(ns, 'svg'); svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('width', '30'); svg.setAttribute('height', '30');
              const arrow = document.createElementNS(ns, 'path');
              arrow.setAttribute('d', 'M4 2.5v17l4.6-4.4 3 6.6 3-1.4-3-6.4H18z');
              arrow.setAttribute('fill', '#111'); arrow.setAttribute('stroke', '#fff'); arrow.setAttribute('stroke-width', '1.6'); arrow.setAttribute('stroke-linejoin', 'round');
              svg.append(arrow); pointer.append(svg);
              document.body.append(pointer);
            }
            requestAnimationFrame(() => { pointer.style.left = x+'px'; pointer.style.top = y+'px'; });
          }, { x: box.x+box.width/2, y: box.y+box.height/2 });
          await delay(550);
          if (step.action === 'type') await target.fill(step.value);
          else {
            await page.evaluate(() => {
              const pointer = document.getElementById('lf-pointer');
              if (!pointer) return;
              const ring = document.createElement('div');
              ring.style.cssText = `position:fixed;left:${parseFloat(pointer.style.left)-16}px;top:${parseFloat(pointer.style.top)-16}px;width:32px;height:32px;border:3px solid #22d3ee;border-radius:50%;pointer-events:none;z-index:2147483646;`;
              document.body.append(ring);
              ring.animate([{ transform: 'scale(.3)', opacity: 1 }, { transform: 'scale(1.8)', opacity: 0 }], { duration: 550 }).onfinish = () => ring.remove();
            });
            await target.click();
          }
        });
      } catch {
        skipped.push({ index: i, reason: step.target ? `Couldn't use the '${safeText(step.target.name, login)}' control.` : `Couldn't complete step ${i+1}.` });
      }
    }
    if (failedMajority(skipped.length, plan.steps.length)) {
      await json('result.json', { state: 'FAILED', skipped, error: 'More than half the steps could not be filmed. Edit the plan and try again.' }); return;
    }
    await card(audio.length-1, 3, manifest.outro.address, manifest.outro.line);
    await progress('Putting it together');
    const list = join(out, 'clips.txt'); await writeFile(list, clips.map(c => `file '${c}'`).join('\n'));
    await writeFile(join(out, 'captions.srt'), captions.join('\n'));
    // A fixed relative filter path avoids shell/filter escaping of user input.
    execFileSync(process.env.FFMPEG_PATH || 'ffmpeg', ['-y','-loglevel','error','-f','concat','-safe','0','-i','clips.txt',
      // Sizes are in libass script units (288 lines tall): 13 is about 32px at 720p, on a dark box.
      // Encoding=-1 lets libass pick each line's direction, so Arabic captions read right to left.
      '-vf',"subtitles=captions.srt:force_style='FontName=Noto Sans,FontSize=13,PrimaryColour=&H00FFFFFF,BorderStyle=3,OutlineColour=&H70000000,Outline=5,Shadow=0,MarginV=14,MarginL=40,MarginR=40,Encoding=-1'", ...codec,
      '-c:a','aac','-b:a','128k','-movflags','+faststart','-t','60','video.mp4'], { cwd: out, timeout: 120000, stdio: 'pipe' });
    ffmpeg(['-i',join(out,'video.mp4'),'-frames:v','1',join(out,'poster.jpg')]);
    await upload('video.mp4', await readFile(join(out,'video.mp4')));
    await upload('poster.jpg', await readFile(join(out,'poster.jpg')));
    await json('result.json', { state: 'READY', durationSeconds: elapsed, skipped });
    await progress('Done');
  } finally { clearInterval(timer); await browser.close(); }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const timeout = setTimeout(() => process.exit(1), 590000);
  try {
    const manifest = process.env.DEMO_MANIFEST_URL
      ? await fetch(process.env.DEMO_MANIFEST_URL, { signal: AbortSignal.timeout(30000) }).then(r => { if (!r.ok) throw new Error(); return r.json(); })
      : JSON.parse(await readFile(process.argv[2], 'utf8'));
    const login = JSON.parse(process.env.DEMO_LOGIN || '{}');
    delete process.env.DEMO_LOGIN; delete process.env.DEMO_MANIFEST_URL;
    await record(manifest, login, process.env.DEMO_OUTPUT || '/tmp/demo-video');
  } catch { console.error('The demo recording could not finish.'); process.exitCode = 1; }
  finally { clearTimeout(timeout); }
}
