import React, { useEffect, useRef, useState } from 'react';
import { LumiAvatar } from './Lumi';
import type { Project } from './ProjectsEditor';
import './design/ai-demo-video.css';

type Step = { action: 'click' | 'type' | 'login' | 'scroll' | 'goto'; target?: { role: string; name: string }; value?: string; path?: string; narration: string };
type Plan = { language: string; steps: Step[] };
type Limits = { projectRemaining: number; accountRemaining: number; runsRemaining: number; plansRemaining: number;
  reason: string; languages: { code: string; name: string }[];
  intro?: { projectName: string; ownerName: string }; outro?: { address: string; line: string } };
type Job = { kind: 'plan' | 'film'; state: string; plan?: Plan; progress?: { label: string; step: number; total: number };
  error?: string; result?: { videoUrl?: string; skipped?: { index: number; reason: string }[] } };
export const estimatedVideoSeconds = (plan: Plan) => 5 + plan.steps.reduce((n, s) => n + s.narration.trim().split(/\s+/).filter(Boolean).length / 2.5 + .5, 0);
const actionText = (step: Step) => step.action === 'click' ? `Click '${step.target?.name}'` : step.action === 'type' ? `Type in '${step.target?.name}'`
  : step.action === 'login' ? 'Sign in with the demo account' : step.action === 'goto' ? `Open ${step.path}` : 'Scroll down';

export function VideoPlanEditor({ plan, change, remaining, busy = false, film }: {
  plan: Plan; change: (plan: Plan) => void; remaining: number; busy?: boolean; film: () => void;
}) {
  const seconds = estimatedVideoSeconds(plan);
  function update(index: number, fields: Partial<Step>) { change({ ...plan, steps: plan.steps.map((s, i) => i === index ? { ...s, ...fields } : s) }); }
  function move(index: number, direction: number) {
    const steps = [...plan.steps]; [steps[index], steps[index+direction]] = [steps[index+direction], steps[index]];
    change({ ...plan, steps });
  }
  return <section aria-label="Review the video plan">
    <p>Review what Lumi will do and say. Edit anything that needs changing.</p>
    <ol className="lf-video-steps">{plan.steps.map((step, i) => <li key={i}>
      <h4>{actionText(step)}</h4>
      <label>Narration for step {i+1}<textarea className="lf-textarea" value={step.narration} maxLength={500} dir="auto"
        onChange={e => update(i, { narration: e.target.value })} /></label>
      {step.action === 'type' && <label>Text to type for step {i+1}<input className="lf-input" value={step.value || ''} maxLength={200}
        onChange={e => update(i, { value: e.target.value })} /></label>}
      <div className="lf-video-actions">
        <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={!i || busy} onClick={() => move(i, -1)} aria-label={`Move step ${i+1} up`}>Up</button>
        <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={i === plan.steps.length-1 || busy} onClick={() => move(i, 1)} aria-label={`Move step ${i+1} down`}>Down</button>
        <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy || plan.steps.length === 1} onClick={() => change({ ...plan, steps: plan.steps.filter((_, j) => i !== j) })}
          aria-label={`Delete step ${i+1}`}>Delete</button>
      </div>
    </li>)}</ol>
    <p role="status">Estimated length: {Math.ceil(seconds)} seconds.{seconds > 50 ? ' Shorten the narration for a tighter video.' : ''}</p>
    {!remaining && <p>You've reached today's limit. Try again tomorrow.</p>}
    <button type="button" className="lf-btn lf-btn--primary" disabled={busy || !remaining || !plan.steps.length || seconds > 60 || plan.steps.some(s => !s.narration.trim())}
      onClick={film}>Film it ({remaining} of 3 left today)</button>
  </section>;
}

const stages = { plan: ['Starting the demo', 'Looking around', 'Writing the plan'],
  film: ['Starting the demo', 'Recording the voice', 'Filming', 'Putting it together'] };

// The live step list: done steps are ticked, the current one is named (e.g. "Filming step 2 of 5").
export function VideoProgress({ job }: { job: Job }) {
  const list = stages[job.kind];
  const label = job.progress?.label || list[0];
  const current = Math.max(0, list.findIndex(stage => label.startsWith(stage)));
  return <div className="lf-video-progress" role="status" aria-live="polite">
    <ol>{list.map((stage, i) => <li key={stage} data-state={i < current ? 'done' : i === current ? 'current' : 'todo'}
      aria-current={i === current ? 'step' : undefined}>
      {i === current ? (label === 'Filming the demo' ? 'Filming' : label) : stage}</li>)}</ol>
  </div>;
}

export function VideoResult({ job, accept, discard, edit, busy = false }: {
  job: Job; accept: () => void; discard: () => void; edit: () => void; busy?: boolean;
}) {
  return <section aria-label="Demo video result">
    {job.result?.videoUrl ? <video src={job.result.videoUrl} controls playsInline preload="metadata" aria-label="Preview your AI demo video" />
      : <p role="status">No video made. {job.error}</p>}
    {!!job.result?.skipped?.length && <><h4>Skipped steps</h4><ul>{job.result.skipped.map(s => <li key={s.index}>Step {s.index+1}: {s.reason}</li>)}</ul></>}
    <div className="lf-video-actions">
      {job.result?.videoUrl && <button type="button" className="lf-btn lf-btn--primary" disabled={busy} onClick={accept}>Use as demo video</button>}
      <button type="button" className="lf-btn lf-btn--secondary" disabled={busy} onClick={edit}>{job.result?.videoUrl ? 'Film again' : 'Edit the plan'}</button>
      <button type="button" className="lf-btn lf-btn--ghost" disabled={busy} onClick={discard}>Discard</button>
    </div>
  </section>;
}

export function AiDemoVideo({ project, accessToken, onAccepted, initiallyOpen = false }: {
  project: Project; accessToken?: string; onAccepted: () => void; initiallyOpen?: boolean;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const [limits, setLimits] = useState<Limits>();
  const [language, setLanguage] = useState('en-US');
  const [plan, setPlan] = useState<Plan>();
  const [planJobId, setPlanJobId] = useState('');
  const [jobId, setJobId] = useState('');
  const [job, setJob] = useState<Job>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [replace, setReplace] = useState(false);
  const request = useRef<{ kind: string; id: string; body: string } | null>(null);
  const base = `/api/projects/${project.id}/ai-video`;
  async function api(path: string, method = 'GET', body?: object, signal?: AbortSignal) {
    const response = await fetch(base+path, { method, headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined, cache: 'no-store', signal });
    if (!response.ok) {
      const result = await response.json().catch(() => null);
      throw new Error(typeof result?.detail === 'string' ? result.detail : 'Lumi could not finish that. Please try again.');
    }
    return response.status === 204 ? null : response.json();
  }
  const refresh = () => api('/limits').then(setLimits).catch(() => setError('Could not check video availability. Try again.'));
  // Limits are checked when the panel opens: each check asks the preview service too.
  useEffect(() => { if (accessToken && open) void refresh(); }, [accessToken, project.id, open]);
  useEffect(() => {
    if (!open || !jobId || job?.state !== 'RUNNING') return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const next: Job = await api('/'+jobId, 'GET', undefined, controller.signal);
        if (controller.signal.aborted) return;
        setJob(next);
        if (next.kind === 'plan' && next.state === 'READY' && next.plan) { setPlan(next.plan); setPlanJobId(jobId); }
        if (next.state !== 'RUNNING') void refresh();
      } catch { if (!controller.signal.aborted) { setError('Could not check progress. Retrying.'); setJob(current => current && ({ ...current })); } }
    }, 2000);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [open, jobId, job, accessToken]);
  async function start(kind: 'plan' | 'film') {
    setBusy(true); setError(''); setNotice(''); setReplace(false);
    const body = kind === 'plan' ? { language } : { language: plan?.language, planJobId, plan };
    const fingerprint = JSON.stringify(body);
    if (!request.current || request.current.kind !== kind || request.current.body !== fingerprint)
      request.current = { kind, id: crypto.randomUUID(), body: fingerprint };
    try {
      const result = await api('/'+kind, 'POST', { ...body, requestId: request.current.id });
      request.current = null; setJobId(result.jobId); setJob({ kind, state: 'RUNNING' });
      if (kind === 'plan') setPlan(undefined);
      void refresh();
    } catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }
  async function discard(close: boolean) {
    setBusy(true); setError('');
    try { if (jobId) await api('/'+jobId, 'DELETE'); setJob(undefined); setJobId(''); if (close) { setOpen(false); setPlan(undefined); } void refresh(); }
    catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }
  async function accept() {
    if (project.hasVideo && !replace) { setReplace(true); return; }
    setBusy(true); setError('');
    try {
      await api('/'+jobId+'/accept', 'POST', { replace });
      setNotice('Demo video added. Publish so visitors can see it.'); setJob(undefined); setPlan(undefined); setJobId(''); setReplace(false);
      onAccepted(); window.dispatchEvent(new Event('livefolio-video-added')); void refresh();
    } catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }
  const remaining = limits ? Math.min(limits.projectRemaining, limits.accountRemaining, limits.runsRemaining) : 0;
  const reason = limits?.reason || (limits && !remaining ? "You've reached today's filming limit." : '');
  const running = job?.state === 'RUNNING';
  return <div className="lf-ai-video">
    <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={!project.hasDeployment || open} onClick={() => setOpen(true)}>
      <LumiAvatar size={18} />Make AI demo video</button>
    {!project.hasDeployment && <p className="lf-hint">Publish this live project first, then Lumi can film it.</p>}
    {open && <section className="lf-video-panel" aria-label={`Lumi demo video for ${project.name || 'your project'}`}>
      <header><LumiAvatar size={32} /><h3>Your demo, with Lumi</h3>
        <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" onClick={() => setOpen(false)}>Close</button></header>
      {!limits && !error && <p role="status" className="lf-hint">Checking what’s available…</p>}
      {reason && <p role="status" className="lf-hint">{reason}</p>}
      {!plan && !running && !job?.result && <>
        <p>Lumi opens your live demo, looks around, and writes a plan you can edit. About a minute.</p>
        <label>Narration and caption language<select className="lf-select" value={language} onChange={e => setLanguage(e.target.value)}>
          {limits?.languages.map(l => <option key={l.code} value={l.code}>{l.name}</option>)}</select></label>
        <button type="button" className="lf-btn lf-btn--primary" disabled={busy || !limits?.plansRemaining || !!reason} onClick={() => void start('plan')}>Draft the plan</button>
      </>}
      {running && <VideoProgress job={job} />}
      {running && <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy} onClick={() => void discard(true)}>Cancel</button>}
      {plan && !running && job?.kind !== 'film' && <>
        <p>Intro: {limits?.intro?.projectName} · {limits?.intro?.ownerName}</p>
        <p>Outro: {limits?.outro?.address} · {limits?.outro?.line}</p>
        <VideoPlanEditor plan={plan} change={setPlan} remaining={remaining} busy={busy} film={() => void start('film')} />
        <button type="button" className="lf-btn lf-btn--ghost" disabled={busy} onClick={() => void discard(true)}>Cancel</button>
      </>}
      {job?.kind === 'film' && !running && <VideoResult job={job} busy={busy} accept={() => void accept()}
        discard={() => void discard(true)} edit={() => void discard(false)} />}
      {replace && <div role="alert" className="lf-video-confirm"><p>This replaces the demo video the project has now. Replace it?</p>
        <div className="lf-video-actions">
          <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" disabled={busy} onClick={() => void accept()}>Replace video</button>
          <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy} onClick={() => setReplace(false)}>Keep current video</button>
        </div></div>}
      {job?.kind === 'plan' && job.state === 'FAILED' && <p role="alert">{job.error}</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
    </section>}
  </div>;
}

export function AiVideoPublishOffer({ token, publicationId }: { token: string; publicationId: string }) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selected, setSelected] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/portfolio/projects', { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal: controller.signal })
      .then(r => r.ok ? r.json() : []).then((items: Project[]) => setProjects(items.filter(p => {
        try { return p.kind === 'live' && p.hasDeployment && !p.aiVideoJobId && localStorage.getItem('lumi_video_hide_'+p.id) !== 'yes'; }
        catch { return p.kind === 'live' && p.hasDeployment && !p.aiVideoJobId; }
      }))).catch(() => {});
    return () => controller.abort();
  }, [token, publicationId]);
  const project = projects[0];
  if (!project) return null;
  return <aside className="lf-video-offer" aria-label="Lumi video offer"><LumiAvatar size={28} />
    {selected === project.id ? <AiDemoVideo project={project} accessToken={token} initiallyOpen onAccepted={() => setProjects(p => p.slice(1))} />
      : <><p>Want a 45-second AI demo video of {project.name}?</p>
        <button type="button" className="lf-btn lf-btn--primary" onClick={() => setSelected(project.id)}>Make one</button>
        <button type="button" className="lf-btn lf-btn--ghost" onClick={() => {
          try { localStorage.setItem('lumi_video_hide_'+project.id, 'yes'); } catch { /* Optional preference. */ }
          setProjects(p => p.slice(1));
        }}>Not now</button></>}
  </aside>;
}
