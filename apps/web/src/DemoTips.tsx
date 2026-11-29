// Lumi's demo tips for live projects: general advice first, then (on "Check my repo")
// a check of the chosen commit. Opens the first time Projects is opened and whenever a
// project is switched to Live, unless the owner chose "Don't show again".
import React, { useEffect, useRef, useState } from 'react';
import { LumiAvatar } from './Lumi';
import { Icon } from './ui/Icon';

export type RepoSettings = {
  repositoryUrl: string; revision: string; dockerfilePath: string; containerPort: number; healthCheckPath: string;
};

const OFF_KEY = 'lumi_demo_tips_off_v1';
const SEEN_KEY = 'lumi_demo_tips_seen_v1';
const read = (key: string) => { try { return localStorage.getItem(key) === 'yes'; } catch { return false; } };
const write = (key: string, on: boolean) => { try { on ? localStorage.setItem(key, 'yes') : localStorage.removeItem(key); } catch { /* not essential */ } };

export const demoTipsOff = () => read(OFF_KEY);
export function demoTipsFirstVisit() {
  if (read(SEEN_KEY) || read(OFF_KEY)) return false;
  write(SEEN_KEY, true);
  return true;
}

const tips: [string, string[]][] = [
  ['Your Dockerfile', [
    'One Dockerfile builds everything: install dependencies and build your app inside it. No docker-compose.',
    'It runs on x86-64 Linux and must build in under 15 minutes. Slim base images and a .dockerignore help.',
    'Start the production server, not a dev server (for example next start, gunicorn or uvicorn, node server.js).',
  ]],
  ['Port and health check', [
    'Listen on 0.0.0.0 at the port you enter as Container port, not on localhost.',
    'The health check path must answer 200 fast, without needing a login or database query.',
  ]],
  ['Size and speed', [
    'The demo gets 0.25 vCPU and 512 MB of memory. Keep workers to one or two.',
    'It sleeps after 10 minutes without visitors and starts again on Launch, so make startup quick.',
  ]],
  ['Data that looks real', [
    'No database is provided and files reset on every start. Use SQLite or an in-memory database.',
    'Seed realistic sample data every time the container starts, so visitors never see empty tables.',
  ]],
  ['A branch just for the demo', [
    'Make a demo branch: seed data, a demo account, mocked paid or external APIs, safe defaults.',
    'Put that branch or its commit in "Branch, tag, or commit". It does not have to be your main branch.',
    'If the app has a login, seed a demo account and enter it under Demo login so visitors can sign in.',
  ]],
  ['Good to know', [
    'Visitors use the demo inside your portfolio page, so don’t block framing (X-Frame-Options, frame-ancestors).',
    'Secrets and settings go in the project’s environment variables, never in the repository.',
  ]],
];

export function DemoTips({ open, onClose, settings, accessToken }: {
  open: boolean; onClose: () => void; settings: () => RepoSettings | null; accessToken?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [off, setOff] = useState(demoTipsOff);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<{ good: string[]; fix: { problem: string; fix: string }[] }>();
  const [ready, setReady] = useState<RepoSettings | null>(null);

  useEffect(() => {
    if (open) {
      setReady(settings());
      setResult(undefined); setError('');
      if (!dialog.current?.open) dialog.current?.showModal();
    } else if (dialog.current?.open) dialog.current.close();
  }, [open]);  // eslint-disable-line react-hooks/exhaustive-deps

  async function check() {
    if (!ready || !accessToken) return;
    setBusy(true); setError(''); setResult(undefined);
    try {
      const response = await fetch('/api/portfolio/lumi/check-repo', {
        method: 'POST', headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(ready),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) { setError(body?.error?.message || 'Lumi couldn’t check the repo. Try again.'); return; }
      setResult(body);
    } catch {
      setError('Couldn’t reach Lumi. Try again.');
    } finally { setBusy(false); }
  }

  return <dialog ref={dialog} className="lumi-tips" aria-labelledby="lumi-tips-title" onClose={onClose}>
    <header>
      <LumiAvatar size={36} />
      <div>
        <h2 id="lumi-tips-title">Make your live demo shine</h2>
        <p>What a repo needs to run well as a live demo on your portfolio.</p>
      </div>
      <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" onClick={onClose}>Close</button>
    </header>

    <section className="lumi-tips-check" aria-label="Check my repo">
      {ready
        ? <>
            <p>Lumi can read <code translate="no">{ready.repositoryUrl.replace('https://github.com/', '')}</code> at <code translate="no">{ready.revision}</code> and tell you what to fix.</p>
            <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" disabled={busy} onClick={() => void check()}>
              {busy ? 'Reading your repo…' : 'Check my repo'}</button>
          </>
        : <p className="lf-hint">Fill in the GitHub repository and the branch or commit, then reopen these tips to have Lumi check your repo.</p>}
      {error && <p className="lf-error" role="alert"><Icon name="alert" />{error}</p>}
      {result && <div className="lumi-tips-result" role="status">
        {result.fix.length > 0 && <><h3>To fix</h3><ul className="lumi-tips-fix">{result.fix.map((item, i) =>
          <li key={i}><strong>{item.problem}</strong><span>{item.fix}</span></li>)}</ul></>}
        {result.good.length > 0 && <><h3>Looks good</h3><ul className="lumi-tips-good">{result.good.map((item, i) => <li key={i}>{item}</li>)}</ul></>}
      </div>}
    </section>

    <div className="lumi-tips-list">
      {tips.map(([title, items]) => <section key={title}>
        <h3>{title}</h3>
        <ul>{items.map(item => <li key={item}>{item}</li>)}</ul>
      </section>)}
    </div>

    <footer>
      <label className="lumi-tips-off">
        <input type="checkbox" checked={off} onChange={event => { setOff(event.target.checked); write(OFF_KEY, event.target.checked); }} />
        Don’t show these tips by themselves again
      </label>
      <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" onClick={onClose}>Got it</button>
    </footer>
  </dialog>;
}
