import React, { useEffect, useState } from 'react';

type Overview = {
  deployments: { id: string; name: string | null; portfolio: string; commit: string | null; current: boolean }[];
  counts: Record<string, number>;
  portfolios: { id: string; subdomain: string; published: boolean; disabled: boolean }[];
  projects: { id: string; name: string | null; portfolio: string; kind: string; deployed: boolean }[];
};

type Policy = {
  activationMode: string;
  prewarmProjectCount: number;
  maxRunningContainersPerPortfolio: number;
  idleTimeoutMinutes: number;
  allowActiveOverflow: boolean;
  replacementPolicy: string;
  heartbeatIntervalSeconds: number;
  sessionExpirationSeconds: number;
  startupTimeoutSeconds: number;
};

async function adminRequest<T>(token: string, path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch('/api/admin' + path, {
    ...options,
    cache: 'no-store',
    headers: { Authorization: `Bearer ${token}`, ...(options.body && { 'Content-Type': 'application/json' }) },
  });
  if (response.status === 401 || response.status === 403) throw new Error('Sign in with an admin account.');
  if (!response.ok) throw new Error('This operation is unavailable. Try again or check the service connection.');
  return response.json();
}

export function AdminDashboard({ token }: { token: string }) {
  const [overview, setOverview] = useState<Overview>();
  const [overviewError, setOverviewError] = useState('');
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    setOverview(undefined);
    setOverviewError('');
    adminRequest<Overview>(token, `/overview?offset=${page * 25}`, { signal: request.signal })
      .then(result => { if (!request.signal.aborted) setOverview(result); })
      .catch(error => { if (!request.signal.aborted) setOverviewError(error.message); });
    return () => request.abort();
  }, [token, page, revision]);

  return <main id="main" className="shell admin-dashboard">
    <h1>Admin dashboard</h1>
    {overviewError ? <><p role="alert">{overviewError}</p>
      <button type="button" onClick={() => setRevision(value => value + 1)}>Retry overview</button></>
      : !overview ? <p role="status">Loading overview…</p> : <>
        <dl className="admin-counts">
          {Object.entries(overview.counts).map(([label, count]) => <div key={label}>
            <dt>{label}</dt><dd>{count}</dd>
          </div>)}
        </dl>
        <section className="admin-panel">
          <h2>Portfolios</h2>
          {overview.portfolios.length === 0 && <p>No portfolios on this page.</p>}
          <ul>{overview.portfolios.map(portfolio => <li key={portfolio.id}>
            <strong>{portfolio.subdomain}</strong> · {portfolio.disabled ? 'Disabled' : portfolio.published ? 'Published' : 'Draft'}
          </li>)}</ul>
        </section>
        <section className="admin-panel">
          <h2>Projects</h2>
          {overview.projects.length === 0 && <p>No projects on this page.</p>}
          <ul>{overview.projects.map(project => <li key={project.id}>
            <strong>{project.name || 'Untitled project'}</strong> · {project.portfolio} · {project.kind}
            {project.kind === 'live' && <PreviewControls token={token} projectId={project.id} deployed={project.deployed} />}
          </li>)}</ul>
        </section>
        <section className="admin-panel">
          <h2>Deployments</h2>
          {overview.deployments.length === 0 && <p>No deployments on this page.</p>}
          <ul>{overview.deployments.map(deployment => <li key={deployment.id}>
            <strong>{deployment.name || 'Untitled project'}</strong> · {deployment.portfolio}
            {deployment.commit && <> · <code>{deployment.commit.slice(0, 12)}</code></>}
            {deployment.current && ' · Current image'}
          </li>)}</ul>
        </section>
        <div className="record-actions">
          <button type="button" disabled={page === 0} onClick={() => setPage(value => value - 1)}>Previous</button>
          <span>Page {page + 1}</span>
          <button type="button" disabled={(page + 1) * 25 >= Math.max(overview.counts.projects, overview.counts.portfolios, overview.counts.deployments)}
            onClick={() => setPage(value => value + 1)}>Next</button>
        </div>
      </>}
    <PolicyEditor token={token} />
  </main>;
}

function PreviewControls({ token, projectId, deployed }: { token: string; projectId: string; deployed: boolean }) {
  const [state, setState] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);

  async function run(stop: boolean) {
    setBusy(true);
    setError('');
    setConfirmStop(false);
    try {
      const result = await adminRequest<{ state: string }>(token,
        `/projects/${projectId}/${stop ? 'stop' : 'preview'}`,
        { method: stop ? 'POST' : 'GET' });
      setState(result.state);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="admin-controls">
    <p role="status">{busy ? 'Checking preview…' : state || (deployed ? 'Image deployed' : 'No deployment recorded')}</p>
    <button type="button" disabled={busy} onClick={() => run(false)}>Check status</button>{' '}
    {confirmStop ? <button type="button" disabled={busy} onClick={() => run(true)}>Confirm stop for all viewers</button>
      : <button type="button" disabled={busy} onClick={() => setConfirmStop(true)}>Stop preview</button>}
    {confirmStop && <button type="button" onClick={() => setConfirmStop(false)}>Cancel</button>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

function PolicyEditor({ token }: { token: string }) {
  const [policy, setPolicy] = useState<Policy>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  async function request(next?: Policy) {
    setBusy(true);
    setMessage('');
    try {
      setPolicy(await adminRequest<Policy>(token, '/runtime-policy', next
        ? { method: 'PUT', body: JSON.stringify(next) } : {}));
      if (next) setMessage('Runtime policy saved.');
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="admin-panel">
    <h2>Preview settings</h2>
    {!policy ? <button type="button" disabled={busy} onClick={() => request()}>Load preview settings</button>
      : <form onSubmit={event => { event.preventDefault(); void request(policy); }}>
        <fieldset disabled={busy} className="record-controls">
          <label>Activation mode<select value={policy.activationMode}
            onChange={event => setPolicy({ ...policy, activationMode: event.target.value })}>
            <option value="PREWARM_ALL">Prewarm in display order</option>
            <option value="PREWARM_FIRST_N">Prewarm the first N projects</option>
            <option value="MANUAL">Launch on demand</option>
            <option value="DISABLED">Disable previews</option>
          </select></label>
          {([
            ['prewarmProjectCount', 'Projects to prewarm', 0, 100],
            ['maxRunningContainersPerPortfolio', 'Soft container limit per portfolio', 1, 100],
            ['idleTimeoutMinutes', 'Idle timeout in minutes', 5, 10],
          ] as const).map(([key, label, min, max]) => <label key={key}>{label}
            <input type="number" required min={min} max={max} value={Number.isNaN(policy[key]) ? '' : policy[key]}
              onChange={event => setPolicy({ ...policy, [key]: event.target.valueAsNumber })} />
          </label>)}
          <button className="button button-primary">Save settings</button>
        </fieldset>
      </form>}
    {busy && <p role="status">Updating preview settings…</p>}
    {message && <p role="status">{message}</p>}
  </section>;
}
