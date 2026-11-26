import React, { useEffect, useEffectEvent, useState } from 'react';
import { Icon } from './ui/Icon';

type Deployment = {
  state: 'SUBMITTING' | 'QUEUED' | 'VALIDATING' | 'BUILDING' | 'IMAGE_READY' | 'FAILED' | null;
  hasDeployment: boolean;
};

const labels = {
  SUBMITTING: 'Waiting for submission',
  QUEUED: 'Queued',
  VALIDATING: 'Validating repository',
  BUILDING: 'Building',
  IMAGE_READY: 'Image ready',
  FAILED: 'Build failed',
};

// Visual pipeline steps. Labels deliberately differ from the status text so the
// status line stays the single source of truth for assistive technology.
const steps = [
  { state: 'QUEUED', label: 'Queue' },
  { state: 'VALIDATING', label: 'Validate' },
  { state: 'BUILDING', label: 'Build' },
  { state: 'IMAGE_READY', label: 'Ready' },
] as const;

async function deploymentRequest(path: string, token: string, method: 'GET' | 'POST', signal?: AbortSignal) {
  const response = await fetch(path, {
    method, signal, cache: 'no-store', headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) throw new Error();
  return await response.json() as Deployment;
}

function stepProgress(state: Deployment['state'], index: number) {
  const current = steps.findIndex(step => step.state === state);
  if (state === 'IMAGE_READY') return 'done';
  if (state === 'FAILED') return 'failed';
  if (current === -1) return 'todo';
  return index < current ? 'done' : index === current ? 'active' : 'todo';
}

export function ProjectDeployment({ id, token, onDeployed, statusOnly = false }: {
  id: string; token: string; onDeployed?: () => void; statusOnly?: boolean;
}) {
  const path = `/api/portfolio/projects/${id}/deployment`;
  const [deployment, setDeployment] = useState<Deployment>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const running = deployment?.state === 'SUBMITTING' || deployment?.state === 'QUEUED' || deployment?.state === 'VALIDATING' ||
    deployment?.state === 'BUILDING';

  useEffect(() => {
    if (busy || error || (deployment && !running)) return;
    const request = new AbortController();
    const timer = window.setTimeout(() => {
      deploymentRequest(path, token, 'GET', request.signal).then(result => {
        if (!request.signal.aborted) setDeployment(result);
      }).catch(() => {
        if (!request.signal.aborted) setError('Could not check the build status.');
      });
    }, running ? 3000 : 0);
    return () => {
      request.abort();
      window.clearTimeout(timer);
    };
  }, [path, token, deployment, running, busy, error, attempt]);

  // Lets the studio's guidance know a build succeeded, without re-running
  // when the parent passes a new callback.
  const notifyDeployed = useEffectEvent(() => onDeployed?.());
  const deployed = Boolean(deployment?.hasDeployment);
  useEffect(() => {
    if (deployed) notifyDeployed();
  }, [deployed]);

  async function deploy() {
    setBusy(true);
    setError('');
    try {
      setDeployment(await deploymentRequest(path, token, 'POST'));
    } catch {
      setError('Could not submit the build. Check status before trying again.');
      setDeployment(undefined);
    } finally {
      setBusy(false);
    }
  }

  const state = deployment?.state ?? null;
  return <div className="lf-pipeline" data-state={busy ? 'SUBMITTING' : state ?? 'NONE'} data-running={running || busy}>
    <div className="lf-pipeline-head">
      <span className="lf-pipeline-title"><Icon name="container" />Live build</span>
      <p role="status" className="lf-pipeline-status">{busy ? 'Submitting build…' : deployment?.state
        ? labels[deployment.state] : deployment ? 'No build requested' : 'Checking deployment…'}</p>
    </div>
    <ol className="lf-pipeline-track" aria-hidden="true">
      {steps.map((step, index) => (
        <li key={step.state} data-progress={stepProgress(state, index)}>
          <span className="lf-pipeline-node">
            {stepProgress(state, index) === 'done' && <Icon name="check" size={11} />}
          </span>
          <span className="lf-pipeline-label">{step.label}</span>
        </li>
      ))}
    </ol>
    {deployment?.state === 'FAILED' && deployment.hasDeployment &&
      <p className="lf-hint">The last working image is still available.</p>}
    {error && <div className="lf-callout" data-tone="danger">
      <Icon name="alert" />
      <div className="lf-callout-body">
        <p role="alert">{error}</p>
        <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={() => {
          setDeployment(undefined);
          setError('');
          setAttempt(value => value + 1);
        }}>Check status again</button>
      </div>
    </div>}
    {deployment && !running && !error && (!statusOnly || state === 'FAILED') && <div className="lf-pipeline-actions">
      <button type="button" className={deployment.hasDeployment ? 'lf-btn lf-btn--secondary lf-btn--sm' : 'lf-btn lf-btn--primary lf-btn--sm'}
        disabled={busy} aria-busy={busy} onClick={deploy}>{statusOnly ? 'Retry build' : deployment.state === 'SUBMITTING' ? 'Retry submission'
          : deployment.hasDeployment ? 'Redeploy' : 'Deploy'}</button>
    </div>}
  </div>;
}
