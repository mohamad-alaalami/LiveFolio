import React, { useEffect, useState } from 'react';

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

async function deploymentRequest(path: string, token: string, method: 'GET' | 'POST', signal?: AbortSignal) {
  const response = await fetch(path, {
    method, signal, cache: 'no-store', headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) throw new Error();
  return await response.json() as Deployment;
}

export function ProjectDeployment({ id, token }: { id: string; token: string }) {
  const path = `/api/portfolio/projects/${id}/deployment`;
  const [deployment, setDeployment] = useState<Deployment>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const running = deployment?.state === 'QUEUED' || deployment?.state === 'VALIDATING' ||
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

  return <div className="project-deployment">
    <p role="status">{busy ? 'Submitting build…' : deployment?.state
      ? labels[deployment.state] : deployment ? 'No build requested' : 'Checking deployment…'}</p>
    {deployment?.state === 'FAILED' && deployment.hasDeployment &&
      <p>The last working image is still available.</p>}
    {error && <><p role="alert">{error}</p>
      <button type="button" onClick={() => {
        setDeployment(undefined);
        setError('');
        setAttempt(value => value + 1);
      }}>Check status again</button></>}
    {deployment && !running && !error && <button type="button" className="button button-outline"
      disabled={busy} onClick={deploy}>{deployment.state === 'SUBMITTING' ? 'Retry submission'
        : deployment.hasDeployment ? 'Redeploy' : 'Deploy'}</button>}
  </div>;
}
