import React, { useEffect, useState, type MouseEvent } from 'react';
import { adminPath, adminSections } from './adminNavigation.js';
import { publicPortfolioUrl } from './Publication';

type Overview = {
  users: number;
  publishedPortfolios: number;
  runningPreviews: number | null;
  failedDeployments: number | null;
  recentActivity: { id: string; portfolio: string; project: string | null; createdAt: string; state: string | null }[];
};

const summaryCounts = [
  ['users', 'Users'],
  ['publishedPortfolios', 'Published portfolios'],
  ['runningPreviews', 'Running previews'],
  ['failedDeployments', 'Failed deployments'],
] as const;

const buildLabels: Record<string, string> = {
  SUBMITTING: 'Submitting', QUEUED: 'Queued', VALIDATING: 'Validating', BUILDING: 'Building',
  IMAGE_READY: 'Image ready', FAILED: 'Failed',
};

type Policy = {
  activationMode: 'PREWARM_ALL' | 'PREWARM_FIRST_N' | 'MANUAL' | 'DISABLED';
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
  if (!response.ok) {
    throw Object.assign(new Error('This operation is unavailable. Try again or check the service connection.'), {
      status: response.status, requestId: response.headers.get('X-Request-ID'),
    });
  }
  return response.json();
}

type Section = typeof adminSections[number][0];

export function AdminDashboard({ token, section, follow }: {
  token: string;
  section: Section;
  follow: (event: MouseEvent<HTMLAnchorElement>, to: string) => void;
}) {
  return <main id="main" className="shell admin-dashboard">
    <h1>Admin dashboard</h1>
    <nav className="admin-navigation" aria-label="Admin sections">
      {adminSections.map(([key, name]) => <a key={key} href={adminPath(key)}
        aria-current={key === section ? 'page' : undefined}
        onClick={event => follow(event, adminPath(key))}>{name}</a>)}
    </nav>
    {section === 'settings' ? <PolicyEditor token={token} />
      : section === 'monitoring' ? <AdminMonitoring token={token} />
      : section === 'overview' ? <AdminOverview token={token} />
      : section === 'deployments' ? <AdminDeployments token={token} />
      : section === 'users' ? <AdminUsers token={token} />
      : section === 'containers' ? <AdminContainers token={token} />
      : <h2>Admin page not found.</h2>}
  </main>;
}

const monitoringMetrics = [
  ['platform_health', 'EC2 status checks', ''],
  ['platform_cpu', 'EC2 CPU', '%'],
  ['preview_cpu', 'Preview CPU', ' CPU units'],
  ['preview_memory', 'Preview memory', ' MiB'],
  ['preview_tasks', 'Preview tasks', ''],
] as const;

type MetricSample = { value: number; timestamp: string };
type MetricReport = { state: string; metrics: Record<string, MetricSample | null> };
type ErrorLog = { id: string; stream: string; timestamp: number; event: string; requestId: string; status: number; route: string | null };
type LogReport = { state: string; events: ErrorLog[]; truncated: boolean };

function AdminMonitoring({ token }: { token: string }) {
  const [source, setSource] = useState('platform');
  const [revision, setRevision] = useState(0);
  const [metrics, setMetrics] = useState<MetricReport>();
  const [logs, setLogs] = useState<LogReport>();
  const [metricError, setMetricError] = useState('');
  const [logError, setLogError] = useState('');

  useEffect(() => {
    const request = new AbortController();
    setMetricError('');
    setMetrics(undefined);
    adminRequest<MetricReport>(token, '/monitoring/metrics', { signal: request.signal })
      .then(report => { if (!request.signal.aborted) setMetrics(report); })
      .catch(error => { if (!request.signal.aborted) setMetricError(monitoringError(error)); });
    return () => request.abort();
  }, [token, revision]);

  useEffect(() => {
    const request = new AbortController();
    setLogError('');
    setLogs(undefined);
    adminRequest<LogReport>(token, '/monitoring/logs?source=' + source, { signal: request.signal })
      .then(report => { if (!request.signal.aborted) setLogs(report); })
      .catch(error => { if (!request.signal.aborted) setLogError(monitoringError(error)); });
    return () => request.abort();
  }, [token, revision, source]);

  return <section className="admin-panel">
    <div className="admin-overview-heading">
      <h2>Monitoring</h2>
      <button type="button" className="button button-outline"
        disabled={(!metrics && !metricError) || (!logs && !logError)}
        onClick={() => setRevision(value => value + 1)}>Refresh</button>
    </div>
    <h3>Health and resources</h3>
    {metricError ? <p role="alert">{metricError}</p> : !metrics ? <p role="status">Loading metrics…</p>
      : metrics.state !== 'available' ? <p role="status">{metrics.state === 'not_configured'
        ? 'CloudWatch metrics are not configured.' : 'CloudWatch metrics are unavailable.'}</p>
      : <dl className="admin-counts admin-monitoring-metrics">
        {monitoringMetrics.filter(([key]) => key in metrics.metrics).map(([key, label, unit]) => {
          const sample = metrics.metrics[key];
          return <div key={key}>
            <dt>{label}</dt>
            <dd>{sample ? key === 'platform_health' ? (sample.value === 0 ? 'Passed' : 'Failed')
              : sample.value.toLocaleString(undefined, { maximumFractionDigits: 2 }) + unit : 'No data'}</dd>
            {sample && <time dateTime={sample.timestamp}>{new Date(sample.timestamp).toLocaleString()}</time>}
          </div>;
        })}
      </dl>}
    <section className="admin-activity">
      <h3>CloudWatch errors</h3>
      <label>Log source<select value={source} onChange={event => {
        setLogs(undefined);
        setLogError('');
        setSource(event.target.value);
      }}>
        <option value="platform">Platform API</option>
        <option value="preview">Preview operations</option>
      </select></label>
      {logError ? <p role="alert">{logError}</p> : !logs ? <p role="status">Loading error events…</p>
        : logs.state !== 'available' ? <p role="status">{logs.state === 'not_configured'
          ? 'This log source is not configured.' : 'This log source is unavailable.'}</p>
        : <>
          {logs.truncated && <p>Results are limited to the most recent records scanned.</p>}
          {logs.events.length === 0 ? <p>No matching error events found in the last hour.</p> : <ul>
            {logs.events.map(event => <li key={event.id}>
              <strong>{event.event === 'livefolio_request_error' ? 'API request error' : 'Preview operation error'}</strong>
              {' · HTTP '}{event.status}
              <time dateTime={new Date(event.timestamp).toISOString()}>{new Date(event.timestamp).toLocaleString()}</time>
              {event.route && <p>Route <code>{event.route}</code></p>}
              <p>Request ID <code>{event.requestId}</code></p>
              <p>CloudWatch stream <code>{event.stream}</code></p>
            </li>)}
          </ul>}
        </>}
    </section>
    <ProjectDiagnostics token={token} />
  </section>;
}

type ProjectRow = { projectId: string; name: string; portfolio: string; buildState: string; buildAt: string; hasWorkingImage: boolean };
type ProjectLogs = {
  state: 'available' | 'not_configured' | 'unavailable';
  name: string;
  portfolio: string;
  build: { state: string | null; updatedAt: string | null; failureReason: string | null; hasWorkingImage: boolean; statusUnavailable?: boolean };
  lines: { timestamp: number; stream: string; message: string }[];
  truncated: boolean;
};

function ProjectDiagnostics({ token }: { token: string }) {
  const [failedOnly, setFailedOnly] = useState(true);
  const [rows, setRows] = useState<ProjectRow[]>();
  const [error, setError] = useState('');
  const [selected, setSelected] = useState('');
  const [report, setReport] = useState<ProjectLogs>();
  const [reportError, setReportError] = useState('');
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    setError('');
    setRows(undefined);
    adminRequest<{ items: ProjectRow[] }>(token, '/monitoring/projects' + (failedOnly ? '?failed=true' : ''), { signal: request.signal })
      .then(result => { if (!request.signal.aborted) setRows(result.items); })
      .catch(failure => { if (!request.signal.aborted) setError(monitoringError(failure)); });
    return () => request.abort();
  }, [token, failedOnly, revision]);

  useEffect(() => {
    if (!selected) return;
    const request = new AbortController();
    setReport(undefined);
    setReportError('');
    adminRequest<ProjectLogs>(token, `/monitoring/projects/${selected}/logs?minutes=60&limit=100`, { signal: request.signal })
      .then(result => { if (!request.signal.aborted) setReport(result); })
      .catch(failure => { if (!request.signal.aborted) setReportError(monitoringError(failure)); });
    return () => request.abort();
  }, [token, selected, revision]);

  return <section className="admin-activity">
    <h3>Live project diagnostics</h3>
    <label><input type="checkbox" checked={failedOnly} onChange={event => { setSelected(''); setFailedOnly(event.target.checked); }} />
      {' '}Only projects whose latest build failed</label>
    {error ? <p role="alert">{error}</p> : !rows ? <p role="status">Loading projects…</p>
      : rows.length === 0 ? <p>No matching live projects.</p> : <ul>
        {rows.map(row => <li key={row.projectId}>
          <strong>{row.name}</strong> · {row.portfolio} · build {row.buildState.toLowerCase().replace('_', ' ')}
          {row.hasWorkingImage ? '' : ' · no working image'}
          <time dateTime={row.buildAt}>{new Date(row.buildAt).toLocaleString()}</time>{' '}
          <button type="button" onClick={() => { setSelected(row.projectId); setRevision(value => value + 1); }}>View logs</button>
        </li>)}
      </ul>}
    {selected && <div aria-live="polite">
      {reportError ? <p role="alert">{reportError}</p> : !report ? <p role="status">Loading logs…</p> : <>
        <h4>{report.name} <small>({report.portfolio})</small></h4>
        <p>Latest build: {report.build.state ?? 'none'}
          {report.build.updatedAt && <> · <time dateTime={report.build.updatedAt}>{new Date(report.build.updatedAt).toLocaleString()}</time></>}
          {report.build.hasWorkingImage ? ' · a working image is still available' : ' · no working image'}</p>
        {report.build.failureReason && <p role="alert">Failure reason: {report.build.failureReason}</p>}
        {report.build.statusUnavailable && <p>Live build status is unavailable.</p>}
        {report.state === 'not_configured' ? <p role="status">Container logs are not configured.</p>
          : report.state === 'unavailable' ? <p role="status">Container logs are unavailable.</p> : <>
            <p>Last hour, newest first, at most 100 lines. Likely secrets are masked; masking is best effort.</p>
            {report.truncated && <p>More lines exist than are shown.</p>}
            {report.lines.length === 0 ? <p>No container output in this window.</p> : <ul className="admin-log-lines">
              {report.lines.map((line, index) => <li key={index}>
                <time dateTime={new Date(line.timestamp).toISOString()}>{new Date(line.timestamp).toLocaleTimeString()}</time>
                {' '}<code>{line.stream}</code> {line.message}
              </li>)}
            </ul>}
          </>}
        <button type="button" onClick={() => setRevision(value => value + 1)}>Refresh logs</button>
      </>}
    </div>}
  </section>;
}

function monitoringError(error: { message: string; requestId?: string }) {
  return error.requestId ? `${error.message} Request ID ${error.requestId}.` : error.message;
}

function AdminOverview({ token }: { token: string }) {
  const [summary, setSummary] = useState<Overview>();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setError('');
    adminRequest<Overview>(token, '/overview/summary', { signal: request.signal })
      .then(result => { if (!request.signal.aborted) setSummary(result); })
      .catch(error => {
        if (!request.signal.aborted) {
          setSummary(undefined);
          setError(error.message);
        }
      })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [token, revision]);

  return <section className="admin-panel">
    <div className="admin-overview-heading">
      <h2>Overview</h2>
      <button type="button" className="button button-outline" disabled={loading}
        onClick={() => setRevision(value => value + 1)}>{error ? 'Retry' : 'Refresh'}</button>
    </div>
    {loading ? <p role="status">Loading overview…</p>
      : error ? <p role="alert">{error}</p>
      : summary && <AdminSummary summary={summary} />}
  </section>;
}

export function AdminSummary({ summary }: { summary: Overview }) {
  return <>
    <dl className="admin-counts">
      {summaryCounts.map(([key, label]) => <div key={key}>
        <dt>{label}</dt><dd>{summary[key]?.toLocaleString() ?? 'Unavailable'}</dd>
      </div>)}
    </dl>
    <section className="admin-activity">
      <h3>Recent deployment activity</h3>
      {summary.recentActivity.length === 0 ? <p>No deployments yet.</p> : <ul>
        {summary.recentActivity.map(item => <li key={item.id}>
          <strong>{item.project || 'Untitled project'}</strong>
          <span> · {item.portfolio} · {buildLabels[item.state ?? ''] ?? 'Status unavailable'}</span>
          <time dateTime={item.createdAt}>{new Date(item.createdAt).toLocaleString()}</time>
        </li>)}
      </ul>}
    </section>
  </>;
}

const userPageSize = 25;
type ManagedPortfolio = { id: string; subdomain: string; published: boolean; disabled: boolean };
type UserPage = {
  items: { id: string; subject: string; portfolio: ManagedPortfolio | null }[];
  hasMore: boolean;
};

function AdminUsers({ token }: { token: string }) {
  const [query, setQuery] = useState('');
  const [filters, setFilters] = useState({ q: '', status: 'all', page: 0, revision: 0 });
  const [result, setResult] = useState<UserPage>();
  const [confirmation, setConfirmation] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  function load(settings: Partial<typeof filters> = {}) {
    setConfirmation(undefined);
    setError('');
    setResult(undefined);
    setFilters(current => ({ ...current, ...settings, revision: current.revision + 1 }));
  }

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      q: filters.q, status: filters.status, offset: String(filters.page * userPageSize),
      limit: String(userPageSize),
    });
    adminRequest<UserPage>(token, '/users?' + params, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        if (data.items.length === 0 && filters.page > 0) {
          setFilters(current => ({ ...current, page: current.page - 1 }));
          return;
        }
        setResult(data);
      })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [token, filters]);

  async function change(portfolio: ManagedPortfolio) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const updated = await adminRequest<ManagedPortfolio>(token, `/portfolios/${portfolio.id}/visibility`, {
        method: 'PUT', body: JSON.stringify({ disabled: !portfolio.disabled }),
      });
      setNotice(`${updated.subdomain} ${updated.disabled ? 'was disabled' : 'was restored'}.`);
      load();
    } catch (error) {
      if ((error as { status?: number }).status === 409) {
        setNotice('Only published portfolios can be disabled. The list has been refreshed.');
        load();
      } else {
        setError((error as Error).message);
      }
    } finally {
      setBusy(false);
    }
  }

  return <section className="admin-panel">
    <h2>Users and portfolios</h2>
    <form className="admin-user-filters" onSubmit={event => {
      event.preventDefault();
      setNotice('');
      load({ q: query.trim(), page: 0 });
    }}>
      <label>Search users or portfolios
        <input type="search" maxLength={128} value={query} onChange={event => setQuery(event.target.value)} />
      </label>
      <label>Portfolio status
        <select value={filters.status} disabled={busy} onChange={event => {
          setNotice('');
          load({ q: query.trim(), status: event.target.value, page: 0 });
        }}>
          <option value="all">All</option>
          <option value="published">Published</option>
          <option value="disabled">Disabled</option>
          <option value="unpublished">Unpublished</option>
          <option value="no-portfolio">No portfolio</option>
        </select>
      </label>
      <button type="submit" disabled={busy} className="button button-outline">Search</button>
    </form>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
    {!result ? error ? <button type="button" onClick={() => load()}>Retry</button>
      : <p role="status">Loading users…</p> : <>
      {result.items.length === 0 ? <p>No users match these filters.</p> : <ul className="admin-user-list">
        {result.items.map(({ id, subject, portfolio }) => <li key={id}>
          <strong>{portfolio?.subdomain || 'No portfolio'}</strong>
          <p>User ID <code>{subject}</code></p>
          {portfolio && <>
            <p>{portfolio.disabled ? 'Disabled' : portfolio.published ? 'Published' : 'Unpublished'}</p>
            <a href={publicPortfolioUrl(portfolio.subdomain)} target="_blank" rel="noreferrer">
              {publicPortfolioUrl(portfolio.subdomain)}
            </a>
            {(portfolio.disabled || portfolio.published) && <div className="record-actions">
              {confirmation === portfolio.id ? <>
                <button type="button" className="button button-primary" disabled={busy}
                  onClick={() => void change(portfolio)}>
                  Confirm {portfolio.disabled ? 'restore' : 'disable'} {portfolio.subdomain}
                </button>
                <button type="button" className="button button-outline" disabled={busy}
                  onClick={() => setConfirmation(undefined)}>Cancel</button>
              </> : <button type="button" className="button button-outline" disabled={busy}
                onClick={() => { setError(''); setConfirmation(portfolio.id); }}>
                {portfolio.disabled ? 'Restore' : 'Disable'} {portfolio.subdomain}
              </button>}
            </div>}
          </>}
        </li>)}
      </ul>}
      <div className="record-actions">
        <button type="button" disabled={busy || filters.page === 0}
          onClick={() => load({ page: filters.page - 1 })}>Previous</button>
        <span>Page {filters.page + 1}</span>
        <button type="button" disabled={busy || !result.hasMore}
          onClick={() => load({ page: filters.page + 1 })}>Next</button>
      </div>
    </>}
  </section>;
}

type Deployment = {
  id: string;
  name: string | null;
  portfolio: string;
  createdAt: string;
  commit: string | null;
  state: string | null;
  current: boolean;
  retryOf: string | null;
  statusUnavailable: boolean;
};
type DeploymentDetails = Deployment & {
  failureReason: string | null;
  canRetry: boolean;
};
type DeploymentPage = { items: Deployment[]; hasMore: boolean };

function AdminDeployments({ token }: { token: string }) {
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [history, setHistory] = useState<DeploymentPage>();
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    setHistory(undefined);
    setError('');
    adminRequest<DeploymentPage>(token, `/deployments?offset=${page * 25}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setHistory(result); })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [token, page, revision]);

  return <section className="admin-panel">
    <h2>Deployments</h2>
    {error ? <><p role="alert">{error}</p><button type="button" onClick={() => setRevision(value => value + 1)}>Reload history</button></>
      : !history ? <p role="status">Loading deployment history…</p>
      : history.items.length === 0 ? <p>No deployments on this page.</p>
      : <ul className="admin-user-list">
        {history.items.map(entry => <li key={entry.id}>
          <strong>{entry.name || 'Untitled project'}</strong> · {entry.portfolio}
          <p>{buildLabels[entry.state ?? ''] ?? 'Status unavailable'}{entry.current && ' · Current image'}
            {entry.statusUnavailable && ' · Live status unavailable'}</p>
          <time dateTime={entry.createdAt}>{new Date(entry.createdAt).toLocaleString()}</time>
          <div className="record-actions">
            <button type="button" className="button button-outline" aria-expanded={selected === entry.id}
              onClick={() => setSelected(selected === entry.id ? undefined : entry.id)}>
              {selected === entry.id ? 'Hide details' : 'View details'}
            </button>
          </div>
          {selected === entry.id && <DeploymentStatus key={entry.id} token={token} id={entry.id} onChange={retryId => {
            setSelected(retryId);
            setPage(0);
            setRevision(value => value + 1);
          }} />}
        </li>)}
      </ul>}
    <div className="record-actions">
      <button type="button" disabled={page === 0 || !history} onClick={() => {
        setSelected(undefined);
        setPage(value => value - 1);
      }}>Previous</button>
      <span>Page {page + 1}</span>
      <button type="button" disabled={!history?.hasMore} onClick={() => {
        setSelected(undefined);
        setPage(value => value + 1);
      }}>Next</button>
      <button type="button" disabled={!history} onClick={() => setRevision(value => value + 1)}>Refresh history</button>
    </div>
  </section>;
}

function DeploymentStatus({ token, id, onChange }: { token: string; id: string; onChange: (retryId: string) => void }) {
  const [details, setDetails] = useState<DeploymentDetails>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmRetry, setConfirmRetry] = useState(false);
  const [revision, setRevision] = useState(0);
  const path = '/deployments/' + id;
  useEffect(() => {
    const controller = new AbortController();
    setDetails(undefined);
    setError('');
    adminRequest<DeploymentDetails>(token, path, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setDetails(result); })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [token, path, revision]);

  async function retry() {
    setBusy(true);
    setError('');
    try {
      const result = await adminRequest<{ id: string }>(token, path + '/retry', { method: 'POST' });
      onChange(result.id);
    } catch (error) {
      setError((error as { status?: number }).status === 409
        ? 'This deployment is no longer eligible for retry. Refresh its status.'
        : (error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="admin-controls">
    {error && <p role="alert">{error}</p>}
    {details ? <>
      <p role="status">{buildLabels[details.state ?? ''] ?? 'Status unavailable'}{details.current && ' · Current image'}</p>
      {details.commit && <p>Commit <code>{details.commit.slice(0, 12)}</code></p>}
      {details.retryOf && <p>Retry of <code>{details.retryOf}</code></p>}
      {details.state === 'FAILED' && <p>{details.failureReason || 'The build failed.'}</p>}
      {details.statusUnavailable && <p>Live status unavailable. Showing the last recorded status.</p>}
      {details.canRetry && (confirmRetry ? <>
        <button type="button" disabled={busy} onClick={() => void retry()}>Confirm retry</button>{' '}
        <button type="button" disabled={busy} onClick={() => setConfirmRetry(false)}>Cancel</button>
      </> : <button type="button" onClick={() => setConfirmRetry(true)}>Retry build</button>)}
    </> : !error && <p role="status">Checking deployment status…</p>}
    {busy && <p role="status">Submitting retry…</p>}
    {(details || error) && <button type="button" disabled={busy} onClick={() => {
      setConfirmRetry(false);
      setRevision(value => value + 1);
    }}>Refresh status</button>}
  </div>;
}

type Container = {
  projectId: string;
  project: string | null;
  portfolio: string;
  owner: string;
  state: 'STARTING' | 'HEALTH_CHECKING' | 'READY' | 'STOPPING';
  previewSessionId: string | null;
  runtimeSeconds: number | null;
};

const containerLabels = {
  STARTING: 'Starting', HEALTH_CHECKING: 'Checking health', READY: 'Ready', STOPPING: 'Stopping',
};
const containerPageSize = 12;

export function formatRuntime(seconds: number | null) {
  if (seconds === null) return 'Unavailable';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  if (hours) return `${hours}h ${minutes}m`;
  return minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;
}

function AdminContainers({ token }: { token: string }) {
  const [data, setData] = useState<{ items: Container[]; hasMore: boolean }>();
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loadError, setLoadError] = useState('');
  const [stopError, setStopError] = useState('');
  const [notice, setNotice] = useState('');
  const [selected, setSelected] = useState<string>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const request = new AbortController();
    setData(undefined);
    setLoadError('');
    adminRequest<{ items: Container[]; hasMore: boolean }>(
      token, `/containers?offset=${page * containerPageSize}`, { signal: request.signal },
    ).then(result => { if (!request.signal.aborted) setData(result); })
      .catch(error => { if (!request.signal.aborted) setLoadError(error.message); });
    return () => request.abort();
  }, [token, page, revision]);

  function refresh() {
    setSelected(undefined);
    setStopError('');
    setRevision(value => value + 1);
  }

  async function stop(item: Container) {
    setBusy(true);
    setNotice('');
    setStopError('');
    try {
      const result = await adminRequest<{ state: string }>(token, `/projects/${item.projectId}/stop`, {
        method: 'POST',
        body: JSON.stringify({ previewSessionId: item.previewSessionId }),
      });
      setNotice(`${item.project || item.portfolio}: ${result.state === 'STOPPED' ? 'Preview stopped.' : 'Preview is stopping.'}`);
      refresh();
    } catch (error) {
      if ((error as { status?: number }).status === 409) {
        refresh();
        setStopError('That preview has changed. Check the refreshed list before trying again.');
      } else {
        setStopError((error as Error).message);
      }
    } finally {
      setBusy(false);
    }
  }

  return <section className="admin-panel">
    <div className="admin-overview-heading">
      <h2>Containers</h2>
      <button type="button" className="button button-outline" disabled={busy || (!data && !loadError)}
        onClick={refresh}>{loadError ? 'Retry' : 'Refresh'}</button>
    </div>
    {notice && <p role="status">{notice}</p>}
    {stopError && <p role="alert">{stopError}</p>}
    {loadError ? <p role="alert">Could not check live preview status. Try again.</p>
      : !data ? <p role="status">Checking live previews…</p> : <>
      {data.items.length ? <ul className="admin-user-list">
        {data.items.map(item => <li key={item.projectId}>
          <strong>{item.project || 'Untitled project'}</strong> · {item.portfolio}
          <p>Owner <code>{item.owner}</code></p>
          <p>{containerLabels[item.state]} · Runtime {formatRuntime(item.runtimeSeconds)}</p>
          {item.previewSessionId && item.state !== 'STOPPING' && <div className="record-actions">
            {selected === item.projectId ? <>
              <button type="button" className="button button-primary" disabled={busy}
                onClick={() => void stop(item)}>Confirm stop for all viewers</button>
              <button type="button" className="button button-outline" disabled={busy}
                onClick={() => setSelected(undefined)}>Cancel</button>
            </> : <button type="button" className="button button-outline" disabled={busy}
              onClick={() => { setStopError(''); setSelected(item.projectId); }}>Stop preview</button>}
          </div>}
        </li>)}
      </ul> : <p>No active previews on this page.</p>}
      <div className="record-actions">
        <button type="button" disabled={busy || page === 0}
          onClick={() => { setSelected(undefined); setPage(value => value - 1); }}>Previous</button>
        <span>Page {page + 1}</span>
        <button type="button" disabled={busy || !data.hasMore}
          onClick={() => { setSelected(undefined); setPage(value => value + 1); }}>Next</button>
      </div>
    </>}
  </section>;
}

export function prewarmCount(policy: Pick<Policy, 'activationMode' | 'prewarmProjectCount' | 'maxRunningContainersPerPortfolio'>) {
  if (policy.activationMode === 'PREWARM_FIRST_N') {
    return Math.min(policy.prewarmProjectCount, policy.maxRunningContainersPerPortfolio);
  }
  return policy.activationMode === 'PREWARM_ALL' ? policy.maxRunningContainersPerPortfolio : 0;
}

function PolicyEditor({ token }: { token: string }) {
  const [saved, setSaved] = useState<Policy>();
  const [draft, setDraft] = useState<Policy>();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setError('');
    adminRequest<Policy>(token, '/runtime-policy', { signal: request.signal })
      .then(policy => {
        if (request.signal.aborted) return;
        setSaved(policy);
        setDraft(policy);
      })
      .catch(error => { if (!request.signal.aborted) setError(error.message); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [token, attempt]);

  const changed = Boolean(saved && draft && (
    saved.activationMode !== draft.activationMode ||
    saved.prewarmProjectCount !== draft.prewarmProjectCount ||
    saved.maxRunningContainersPerPortfolio !== draft.maxRunningContainersPerPortfolio ||
    saved.idleTimeoutMinutes !== draft.idleTimeoutMinutes
  ));

  function change(policy: Policy) {
    setDraft(policy);
    setError('');
    setNotice('');
  }

  async function save(policy: Policy) {
    if (!changed || saving) return;
    setSaving(true);
    setNotice('');
    setError('');
    try {
      const updated = await adminRequest<Policy>(token, '/runtime-policy', {
        method: 'PUT', body: JSON.stringify(policy),
      });
      setSaved(updated);
      setDraft(updated);
      setNotice('Settings saved. New visits use this policy without republishing.');
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return <section className="admin-panel admin-preview-settings">
    <h2>Preview settings</h2>
    {loading ? <p role="status">Loading preview settings…</p> : draft ? (
      <form onSubmit={event => { event.preventDefault(); void save(draft); }}>
        <fieldset disabled={saving} className="record-controls">
          <label>Activation mode<select value={draft.activationMode}
            onChange={event => change({
              ...draft,
              activationMode: event.target.value as Policy['activationMode'],
              prewarmProjectCount: !Number.isInteger(draft.prewarmProjectCount) ||
                draft.prewarmProjectCount < 0 || draft.prewarmProjectCount > 100
                ? (saved?.prewarmProjectCount ?? draft.prewarmProjectCount) : draft.prewarmProjectCount,
            })}>
            <option value="PREWARM_ALL">Prewarm in display order</option>
            <option value="PREWARM_FIRST_N">Prewarm the first N projects</option>
            <option value="MANUAL">Launch on demand</option>
            <option value="DISABLED">Disable previews</option>
          </select></label>
          <label>Projects to prewarm (N)
            <input type="number" required min={0} max={100} step={1}
              disabled={draft.activationMode !== 'PREWARM_FIRST_N'}
              value={Number.isNaN(draft.prewarmProjectCount) ? '' : draft.prewarmProjectCount}
              onChange={event => change({ ...draft, prewarmProjectCount: event.target.valueAsNumber })} />
          </label>
          {([
            ['maxRunningContainersPerPortfolio', 'Soft container limit per portfolio', 1, 100],
            ['idleTimeoutMinutes', 'Idle timeout in minutes', 5, 10],
          ] as const).map(([key, label, min, max]) => <label key={key}>{label}
            <input type="number" required min={min} max={max} step={1} value={Number.isNaN(draft[key]) ? '' : draft[key]}
              onChange={event => change({ ...draft, [key]: event.target.valueAsNumber })} />
          </label>)}
          <p>Automatic starts per visit: {Number.isFinite(prewarmCount(draft)) ? `up to ${prewarmCount(draft)}` : 'Unavailable'}</p>
          <p>Active previews may exceed the soft limit: {draft.allowActiveOverflow ? 'Yes' : 'No'}</p>
          <p>Hard maximum runtime: Pending runtime support</p>
          <div className="record-actions">
            <button className="button button-primary" disabled={!changed}>{saving ? 'Saving…' : 'Save settings'}</button>
            <button className="button button-outline" type="button" disabled={!changed}
              onClick={() => { if (saved) change(saved); }}>Discard changes</button>
          </div>
        </fieldset>
      </form>
    ) : <button type="button" className="button button-outline"
      onClick={() => setAttempt(value => value + 1)}>Retry loading settings</button>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
