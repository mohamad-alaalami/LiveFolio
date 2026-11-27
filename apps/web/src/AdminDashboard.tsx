import React, { useEffect, useState, type MouseEvent, type ReactNode } from 'react';
import { adminPath, adminSections } from './adminNavigation.js';
import { publicPortfolioUrl } from './Publication';
import { Icon, type IconName } from './ui/Icon';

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
  IMAGE_READY: 'Image ready to start', FAILED: 'Failed',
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
  return <main id="main" className="lf-surface lf-admin">
    <aside className="lf-admin-rail">
      <h1 className="lf-admin-heading">Admin dashboard</h1>
      <nav className="lf-admin-nav" aria-label="Admin sections">
        <ul>
          {adminSections.map(([key, name]) => <li key={key} className="lf-admin-nav-item">
            <a className="lf-admin-nav-link" href={adminPath(key)}
              aria-current={key === section ? 'page' : undefined}
              onClick={event => follow(event, adminPath(key))}>{name}</a>
            <Icon name={sectionIcons[key]} className="lf-admin-nav-icon" />
          </li>)}
        </ul>
      </nav>
    </aside>
    <div className="lf-admin-content">
      {section === 'settings' ? <PolicyEditor token={token} />
        : section === 'monitoring' ? <AdminMonitoring token={token} />
        : section === 'overview' ? <AdminOverview token={token} follow={follow} />
        : section === 'deployments' ? <AdminDeployments token={token} />
        : section === 'users' ? <AdminUsers token={token} />
        : section === 'containers' ? <AdminContainers token={token} />
        : <section className="lf-admin-panel">
          <h2 className="lf-admin-title">Admin page not found.</h2>
          <p className="lf-admin-desc">Choose a section from the list.</p>
        </section>}
    </div>
  </main>;
}

const sectionIcons: Record<Section, IconName> = {
  overview: 'overview', users: 'users', deployments: 'container',
  containers: 'server', monitoring: 'activity', settings: 'sliders',
};

type Tone = 'live' | 'active' | 'danger' | 'neutral';

function buildTone(state: string | null): Tone {
  if (state === 'IMAGE_READY') return 'live';
  if (state === 'FAILED') return 'danger';
  return state && state in buildLabels ? 'active' : 'neutral';
}

function PanelHead({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <header className="lf-admin-head">
    <div>
      <h2 className="lf-admin-title">{title}</h2>
      <p className="lf-admin-desc">{description}</p>
    </div>
    {action}
  </header>;
}

function Status({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className="lf-admin-status" data-tone={tone}>{children}</span>;
}

function Loading({ label }: { label: string }) {
  return <p role="status" className="lf-admin-loading"><span className="lf-signal-dot" data-active="true" />{label}</p>;
}

function Alert({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return <div className="lf-callout" data-tone="danger">
    <Icon name="alert" />
    <div className="lf-callout-body"><p role="alert">{children}</p>{action}</div>
  </div>;
}

function Notice({ children }: { children: ReactNode }) {
  return <p role="status" className="lf-admin-notice"><Icon name="check" />{children}</p>;
}

function RefreshButton({ label, disabled, onClick }: { label: string; disabled?: boolean; onClick: () => void }) {
  return <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={disabled} onClick={onClick}>
    <Icon name="retry" size={14} />{label}
  </button>;
}

function Pager({ page, previousDisabled, nextDisabled, onPrevious, onNext }: {
  page: number; previousDisabled: boolean; nextDisabled: boolean; onPrevious: () => void; onNext: () => void;
}) {
  return <div className="lf-admin-pager">
    <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={previousDisabled} onClick={onPrevious}>
      <Icon name="left" size={14} />Previous</button>
    <span className="lf-admin-page">Page {page + 1}</span>
    <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={nextDisabled} onClick={onNext}>
      Next<Icon name="right" size={14} /></button>
  </div>;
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

  return <section className="lf-admin-panel">
    <PanelHead title="Monitoring" description="Health, resource use, and recent errors from CloudWatch."
      action={<RefreshButton label="Refresh" disabled={(!metrics && !metricError) || (!logs && !logError)}
        onClick={() => setRevision(value => value + 1)} />} />
    <section className="lf-admin-block">
    <h3 className="lf-admin-subtitle">Health and resources</h3>
    {metricError ? <Alert>{metricError}</Alert> : !metrics ? <Loading label="Loading metrics…" />
      : metrics.state !== 'available' ? <p role="status" className="lf-admin-empty">{metrics.state === 'not_configured'
        ? 'CloudWatch metrics are not configured.' : 'CloudWatch metrics are unavailable.'}</p>
      : <dl className="lf-admin-stats">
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
    </section>
    <section className="lf-admin-block">
      <div className="lf-admin-block-head">
      <h3 className="lf-admin-subtitle">CloudWatch errors</h3>
      <label className="lf-admin-inline-field"><span className="lf-label">Log source</span><select className="lf-select" value={source} onChange={event => {
        setLogs(undefined);
        setLogError('');
        setSource(event.target.value);
      }}>
        <option value="platform">Platform API</option>
        <option value="preview">Preview operations</option>
      </select></label>
      </div>
      {logError ? <Alert>{logError}</Alert> : !logs ? <Loading label="Loading error events…" />
        : logs.state !== 'available' ? <p role="status" className="lf-admin-empty">{logs.state === 'not_configured'
          ? 'This log source is not configured.' : 'This log source is unavailable.'}</p>
        : <>
          {logs.truncated && <p className="lf-hint">Results are limited to the most recent records scanned.</p>}
          {logs.events.length === 0 ? <p className="lf-admin-empty">No matching error events found in the last hour.</p> : <ul className="lf-admin-list">
            {logs.events.map(event => <li key={event.id} className="lf-admin-row">
              <span className="lf-admin-dot" data-tone="danger" aria-hidden="true" />
              <div className="lf-admin-row-main">
                <p className="lf-admin-row-title">{event.event === 'livefolio_request_error' ? 'API request error' : 'Preview operation error'}</p>
                <dl className="lf-admin-facts">
                  {event.route && <div><dt>Route</dt><dd><code>{event.route}</code></dd></div>}
                  <div><dt>Request ID</dt><dd><code>{event.requestId}</code></dd></div>
                  <div><dt>CloudWatch stream</dt><dd><code>{event.stream}</code></dd></div>
                </dl>
              </div>
              <div className="lf-admin-row-side">
                <Status tone="danger">HTTP {event.status}</Status>
                <time dateTime={new Date(event.timestamp).toISOString()}>{new Date(event.timestamp).toLocaleString()}</time>
              </div>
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

function AdminOverview({ token, follow }: {
  token: string; follow: (event: MouseEvent<HTMLAnchorElement>, to: string) => void;
}) {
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

  return <section className="lf-admin-panel">
    <PanelHead title="Overview" description="Platform activity at a glance."
      action={<RefreshButton label={error ? 'Retry' : 'Refresh'} disabled={loading}
        onClick={() => setRevision(value => value + 1)} />} />
    {loading ? <Loading label="Loading overview…" />
      : error ? <Alert>{error}</Alert>
      : summary && <AdminSummary summary={summary} />}
    <div className="lf-admin-overview-panels">
      <OverviewPolicy token={token} revision={revision} follow={follow} />
      <OverviewResources token={token} revision={revision} follow={follow} />
    </div>
  </section>;
}

function OverviewPolicy({ token, revision, follow }: {
  token: string; revision: number; follow: (event: MouseEvent<HTMLAnchorElement>, to: string) => void;
}) {
  const [policy, setPolicy] = useState<Policy>();
  const [error, setError] = useState('');
  useEffect(() => {
    const request = new AbortController();
    setPolicy(undefined);
    setError('');
    adminRequest<Policy>(token, '/runtime-policy', { signal: request.signal })
      .then(result => { if (!request.signal.aborted) setPolicy(result); })
      .catch(() => { if (!request.signal.aborted) setError('Preview settings are unavailable.'); });
    return () => request.abort();
  }, [token, revision]);
  const mode = {
    PREWARM_ALL: 'Start projects when a portfolio opens', PREWARM_FIRST_N: 'Start selected number when a portfolio opens',
    MANUAL: 'Visitors start previews manually', DISABLED: 'Previews disabled',
  }[policy?.activationMode ?? 'DISABLED'];
  return <section className="lf-admin-block lf-admin-overview-card">
    <div className="lf-admin-block-head"><h3 className="lf-admin-subtitle">Preview configuration</h3>
      <a href="/admin/settings" onClick={event => follow(event, '/admin/settings')}>Edit settings</a></div>
    {error ? <p role="status" className="lf-admin-empty">{error}</p> : !policy ? <Loading label="Loading preview settings…" />
      : <dl className="lf-admin-facts">
        <div><dt>Start mode</dt><dd>{mode}</dd></div>
        <div><dt>Projects to start automatically</dt><dd>{prewarmCount(policy) > 0 ? `Up to ${prewarmCount(policy)}` : 'None'}</dd></div>
        <div><dt>Soft container limit per portfolio</dt><dd>{policy.maxRunningContainersPerPortfolio}</dd></div>
        <div><dt>Stop after no active viewers</dt><dd>{policy.idleTimeoutMinutes} minutes</dd></div>
        <div><dt>Protect active previews beyond limit</dt><dd>{policy.allowActiveOverflow ? 'Yes' : 'No'}</dd></div>
        <div><dt>When capacity is full</dt><dd>{policy.replacementPolicy === 'INACTIVE_LRU'
          ? 'Stop the least recently used inactive preview' : policy.replacementPolicy}</dd></div>
        <div><dt>Viewer heartbeat</dt><dd>Every {policy.heartbeatIntervalSeconds} seconds</dd></div>
        <div><dt>Viewer session expires</dt><dd>After {policy.sessionExpirationSeconds} seconds</dd></div>
        <div><dt>Startup timeout</dt><dd>{policy.startupTimeoutSeconds} seconds</dd></div>
      </dl>}
  </section>;
}

function OverviewResources({ token, revision, follow }: {
  token: string; revision: number; follow: (event: MouseEvent<HTMLAnchorElement>, to: string) => void;
}) {
  const [report, setReport] = useState<MetricReport>();
  const [error, setError] = useState('');
  useEffect(() => {
    const request = new AbortController();
    setReport(undefined);
    setError('');
    adminRequest<MetricReport>(token, '/monitoring/metrics', { signal: request.signal })
      .then(result => { if (!request.signal.aborted) setReport(result); })
      .catch(() => { if (!request.signal.aborted) setError('CloudWatch metrics are unavailable.'); });
    return () => request.abort();
  }, [token, revision]);
  const items = [
    ['preview_memory', 'Preview RAM used', ' MiB'],
    ['preview_cpu', 'Preview CPU used', ' CPU units'],
    ['preview_tasks', 'Preview tasks', ''],
    ['platform_cpu', 'Platform EC2 CPU', '%'],
  ] as const;
  return <section className="lf-admin-block lf-admin-overview-card">
    <div className="lf-admin-block-head"><h3 className="lf-admin-subtitle">Resource use</h3>
      <a href="/admin/monitoring" onClick={event => follow(event, '/admin/monitoring')}>Open monitoring</a></div>
    {error ? <p role="status" className="lf-admin-empty">{error}</p> : !report ? <Loading label="Loading CloudWatch metrics…" />
      : report.state !== 'available' ? <p role="status" className="lf-admin-empty">{report.state === 'not_configured'
        ? 'CloudWatch metrics are not configured on the backend.' : 'CloudWatch metrics are unavailable.'}</p>
        : <><dl className="lf-admin-stats">
          {items.filter(([key]) => key in report.metrics).map(([key, label, unit]) => {
            const sample = report.metrics[key];
            return <div key={key} data-unavailable={!sample || undefined}><dt>{label}</dt><dd>{sample
              ? sample.value.toLocaleString(undefined, { maximumFractionDigits: 2 }) + unit : 'No recent data'}</dd>
              {sample && <time dateTime={sample.timestamp}>{new Date(sample.timestamp).toLocaleString()}</time>}</div>;
          })}
        </dl><p className="lf-hint">Preview readings appear after a container runs. CloudWatch can take a few minutes to report them.</p></>}
  </section>;
}

export function AdminSummary({ summary }: { summary: Overview }) {
  return <>
    <dl className="lf-admin-stats">
      {summaryCounts.map(([key, label]) => <div key={key} data-unavailable={summary[key] === null || undefined}>
        <dt>{label}</dt><dd>{summary[key]?.toLocaleString() ?? 'Unavailable'}</dd>
      </div>)}
    </dl>
    <section className="lf-admin-block">
      <h3 className="lf-admin-subtitle">Recent deployment activity</h3>
      {summary.recentActivity.length === 0 ? <p className="lf-admin-empty">No deployments yet.</p> : <ul className="lf-admin-list">
        {summary.recentActivity.map(item => <li key={item.id} className="lf-admin-row">
          <span className="lf-admin-dot" data-tone={buildTone(item.state)} aria-hidden="true" />
          <div className="lf-admin-row-main">
            <p className="lf-admin-row-title">{item.project || 'Untitled project'}</p>
            <p className="lf-admin-row-meta">{item.portfolio} · {buildLabels[item.state ?? ''] ?? 'Status unavailable'}</p>
          </div>
          <div className="lf-admin-row-side">
            <time dateTime={item.createdAt}>{new Date(item.createdAt).toLocaleString()}</time>
          </div>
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

  return <section className="lf-admin-panel">
    <PanelHead title="Users and portfolios"
      description="Find accounts and control whether their published portfolios are visible." />
    <form className="lf-admin-filters" onSubmit={event => {
      event.preventDefault();
      setNotice('');
      load({ q: query.trim(), page: 0 });
    }}>
      <label className="lf-field"><span className="lf-label">Search users or portfolios</span>
        <span className="lf-affix"><Icon name="search" />
          <input className="lf-input" type="search" maxLength={128} value={query} autoComplete="off" spellCheck={false}
            placeholder="Address or user ID…" onChange={event => setQuery(event.target.value)} /></span>
      </label>
      <label className="lf-field"><span className="lf-label">Portfolio status</span>
        <select className="lf-select" value={filters.status} disabled={busy} onChange={event => {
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
      <button type="submit" disabled={busy} className="lf-btn lf-btn--secondary">Search</button>
    </form>
    {notice && <Notice>{notice}</Notice>}
    {error && <Alert>{error}</Alert>}
    {!result ? error ? <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm lf-admin-start" onClick={() => load()}>Retry</button>
      : <Loading label="Loading users…" /> : <>
      {result.items.length === 0 ? <p className="lf-admin-empty">No users match these filters.</p> : <ul className="lf-admin-list">
        {result.items.map(({ id, subject, portfolio }) => <li key={id} className="lf-admin-row">
          <span className="lf-admin-avatar" aria-hidden="true">{(portfolio?.subdomain || '?').charAt(0).toUpperCase()}</span>
          <div className="lf-admin-row-main">
            <p className="lf-admin-row-title">{portfolio?.subdomain || 'No portfolio'}</p>
            <p className="lf-admin-row-meta">User ID <code>{subject}</code></p>
            {portfolio && <a className="lf-admin-link" href={publicPortfolioUrl(portfolio.subdomain)} target="_blank" rel="noreferrer">
              {publicPortfolioUrl(portfolio.subdomain)}
            </a>}
          </div>
          {portfolio && <div className="lf-admin-row-side">
            <Status tone={portfolio.disabled ? 'danger' : portfolio.published ? 'live' : 'neutral'}>
              {portfolio.disabled ? 'Disabled' : portfolio.published ? 'Published' : 'Unpublished'}
            </Status>
            {(portfolio.disabled || portfolio.published) && <div className="lf-admin-actions">
              {confirmation === portfolio.id ? <>
                <button type="button" className={portfolio.disabled ? 'lf-btn lf-btn--primary lf-btn--sm' : 'lf-btn lf-btn--danger-solid lf-btn--sm'}
                  disabled={busy} onClick={() => void change(portfolio)}>
                  Confirm {portfolio.disabled ? 'restore' : 'disable'} {portfolio.subdomain}
                </button>
                <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy}
                  onClick={() => setConfirmation(undefined)}>Cancel</button>
              </> : <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={busy}
                onClick={() => { setError(''); setConfirmation(portfolio.id); }}>
                {portfolio.disabled ? 'Restore' : 'Disable'} {portfolio.subdomain}
              </button>}
            </div>}
          </div>}
        </li>)}
      </ul>}
      <Pager page={filters.page} previousDisabled={busy || filters.page === 0} nextDisabled={busy || !result.hasMore}
        onPrevious={() => load({ page: filters.page - 1 })} onNext={() => load({ page: filters.page + 1 })} />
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

  return <section className="lf-admin-panel">
    <PanelHead title="Deployments" description="Image build history for live projects. An image can be ready while its preview is stopped."
      action={<RefreshButton label="Refresh history" disabled={!history} onClick={() => setRevision(value => value + 1)} />} />
    <div className="lf-admin-explainer"><div><strong>1. Image build</strong><span>The repository is built into a reusable container image. “Image ready” means visitors can start it.</span></div>
      <div><strong>2. Running preview</strong><span>A separate ECS Fargate task starts when the portfolio policy or a visitor requests it. See Containers for tasks running now.</span></div></div>
    {error ? <Alert action={<button type="button" className="lf-btn lf-btn--secondary lf-btn--sm"
      onClick={() => setRevision(value => value + 1)}>Reload history</button>}>{error}</Alert>
      : !history ? <Loading label="Loading deployment history…" />
      : history.items.length === 0 ? <p className="lf-admin-empty">No deployments on this page.</p>
      : <ul className="lf-admin-list">
        {history.items.map(entry => <li key={entry.id} className="lf-admin-row">
          <span className="lf-admin-dot" data-tone={buildTone(entry.state)} aria-hidden="true" />
          <div className="lf-admin-row-main">
            <p className="lf-admin-row-title">{entry.name || 'Untitled project'}</p>
            <p className="lf-admin-row-meta">{entry.portfolio} · {buildLabels[entry.state ?? ''] ?? 'Status unavailable'}
              {entry.current && ' · Current image'}{entry.statusUnavailable && ' · Build status unavailable'}</p>
          </div>
          <div className="lf-admin-row-side">
            <time dateTime={entry.createdAt}>{new Date(entry.createdAt).toLocaleString()}</time>
            <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm lf-admin-toggle" aria-expanded={selected === entry.id}
              onClick={() => setSelected(selected === entry.id ? undefined : entry.id)}>
              {selected === entry.id ? 'Hide details' : 'View details'}<Icon name="down" size={14} />
            </button>
          </div>
          {selected === entry.id && <DeploymentStatus key={entry.id} token={token} id={entry.id} onChange={retryId => {
            setSelected(retryId);
            setPage(0);
            setRevision(value => value + 1);
          }} />}
        </li>)}
      </ul>}
    <Pager page={page} previousDisabled={page === 0 || !history} nextDisabled={!history?.hasMore}
      onPrevious={() => { setSelected(undefined); setPage(value => value - 1); }}
      onNext={() => { setSelected(undefined); setPage(value => value + 1); }} />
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

  return <div className="lf-admin-detail">
    {error && <Alert>{error}</Alert>}
    {details ? <>
      <p role="status" className="lf-admin-detail-status">
        <Status tone={buildTone(details.state)}>{buildLabels[details.state ?? ''] ?? 'Status unavailable'}</Status>
        {details.current && 'Current image'}
      </p>
      {details.state === 'IMAGE_READY' && <p className="lf-hint">The image is built. This does not mean a preview task is running; check Containers for current runtime status.</p>}
      {(details.commit || details.retryOf) && <dl className="lf-admin-facts">
        {details.commit && <div><dt>Commit</dt><dd><code>{details.commit.slice(0, 12)}</code></dd></div>}
        {details.retryOf && <div><dt>Retry of</dt><dd><code>{details.retryOf}</code></dd></div>}
      </dl>}
      {details.state === 'FAILED' && <p className="lf-admin-failure">{details.failureReason || 'The build failed.'}</p>}
      {details.statusUnavailable && <p className="lf-hint">Build status unavailable. Showing the last recorded status.</p>}
    </> : !error && <Loading label="Checking deployment status…" />}
    {busy && <Loading label="Submitting retry…" />}
    {(details || error) && <div className="lf-admin-actions">
      {details?.canRetry && (confirmRetry ? <>
        <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" disabled={busy} onClick={() => void retry()}>Confirm retry</button>
        <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy} onClick={() => setConfirmRetry(false)}>Cancel</button>
      </> : <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={() => setConfirmRetry(true)}>Retry build</button>)}
      <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy} onClick={() => {
        setConfirmRetry(false);
        setRevision(value => value + 1);
      }}>Refresh status</button>
    </div>}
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

  return <section className="lf-admin-panel">
    <PanelHead title="Running previews" description="ECS Fargate tasks starting, serving, or stopping right now. These are separate from built images. Stopping one ends it for everyone viewing it."
      action={<RefreshButton label={loadError ? 'Retry' : 'Refresh'} disabled={busy || (!data && !loadError)} onClick={refresh} />} />
    {notice && <Notice>{notice}</Notice>}
    {stopError && <Alert>{stopError}</Alert>}
    {loadError ? <Alert>Could not check live preview status. Try again.</Alert>
      : !data ? <Loading label="Checking live previews…" /> : <>
      {data.items.length ? <ul className="lf-admin-list">
        {data.items.map(item => <li key={item.projectId} className="lf-admin-row">
          <span className="lf-admin-dot" aria-hidden="true"
            data-tone={item.state === 'READY' ? 'live' : item.state === 'STOPPING' ? 'neutral' : 'active'} />
          <div className="lf-admin-row-main">
            <p className="lf-admin-row-title">{item.project || 'Untitled project'}</p>
            <p className="lf-admin-row-meta">{item.portfolio}</p>
            <p className="lf-admin-row-meta">Owner <code>{item.owner}</code></p>
          </div>
          <div className="lf-admin-row-side">
            <p className="lf-admin-row-meta">{containerLabels[item.state]} · Runtime {formatRuntime(item.runtimeSeconds)}</p>
            {item.previewSessionId && item.state !== 'STOPPING' && <div className="lf-admin-actions">
              {selected === item.projectId ? <>
                <button type="button" className="lf-btn lf-btn--danger-solid lf-btn--sm" disabled={busy}
                  onClick={() => void stop(item)}>Confirm stop for all viewers</button>
                <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={busy}
                  onClick={() => setSelected(undefined)}>Cancel</button>
              </> : <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={busy}
                onClick={() => { setStopError(''); setSelected(item.projectId); }}>Stop preview</button>}
            </div>}
          </div>
        </li>)}
      </ul> : <p className="lf-admin-empty">No active previews on this page.</p>}
      <Pager page={page} previousDisabled={busy || page === 0} nextDisabled={busy || !data.hasMore}
        onPrevious={() => { setSelected(undefined); setPage(value => value - 1); }}
        onNext={() => { setSelected(undefined); setPage(value => value + 1); }} />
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

  return <section className="lf-admin-panel">
    <PanelHead title="Preview settings"
      description="Choose when project previews start and when idle previews stop. Changes apply to new visits without republishing." />
    {loading ? <Loading label="Loading preview settings…" /> : draft ? (
      <form className="lf-admin-form" onSubmit={event => { event.preventDefault(); void save(draft); }}>
        <fieldset disabled={saving} className="lf-admin-fieldset">
          <legend className="lf-visually-hidden">Preview policy</legend>
          <section className="lf-admin-setting-group" aria-labelledby="lf-start-heading">
            <div className="lf-admin-setting-heading"><span className="lf-admin-setting-number">01</span><div><h3 id="lf-start-heading">When visitors open a portfolio</h3><p>Choose which live projects start automatically. Projects beyond the limit can still be opened by a visitor.</p></div></div>
          <div className="lf-admin-form-grid">
          <label className="lf-field lf-span-2"><span className="lf-label">Start previews</span><select className="lf-select" value={draft.activationMode}
            onChange={event => change({
              ...draft,
              activationMode: event.target.value as Policy['activationMode'],
              prewarmProjectCount: !Number.isInteger(draft.prewarmProjectCount) ||
                draft.prewarmProjectCount < 0 || draft.prewarmProjectCount > 100
                ? (saved?.prewarmProjectCount ?? draft.prewarmProjectCount) : draft.prewarmProjectCount,
            })}>
            <option value="PREWARM_ALL">Start projects automatically, up to the limit</option>
            <option value="PREWARM_FIRST_N">Start a chosen number of projects</option>
            <option value="MANUAL">Only start when a visitor presses Launch</option>
            <option value="DISABLED">Turn off live previews</option>
          </select></label>
          {draft.activationMode === 'PREWARM_FIRST_N' && <label className="lf-field"><span className="lf-label">How many projects to start</span>
            <input className="lf-input" type="number" inputMode="numeric" required min={0} max={100} step={1}
              value={Number.isNaN(draft.prewarmProjectCount) ? '' : draft.prewarmProjectCount}
              onChange={event => change({ ...draft, prewarmProjectCount: event.target.valueAsNumber })} />
            <span className="lf-admin-field-help">Projects start in the order shown on the portfolio. The running limit below still applies.</span>
          </label>}
          </div>
          <p className="lf-admin-setting-result">{Number.isFinite(prewarmCount(draft))
            ? prewarmCount(draft) > 0
              ? `Opening a portfolio starts up to ${prewarmCount(draft)} project${prewarmCount(draft) === 1 ? '' : 's'} automatically.`
              : 'Opening a portfolio does not start any projects automatically.'
            : 'Automatic start count is unavailable.'}</p>
          </section>
          <section className="lf-admin-setting-group" aria-labelledby="lf-capacity-heading">
            <div className="lf-admin-setting-heading"><span className="lf-admin-setting-number">02</span><div><h3 id="lf-capacity-heading">Running capacity</h3><p>This is a soft limit per portfolio, not a cap on images or published projects.</p></div></div>
            <label className="lf-field"><span className="lf-label">Running previews per portfolio</span>
              <input className="lf-input" type="number" inputMode="numeric" required min={1} max={100} step={1}
                value={Number.isNaN(draft.maxRunningContainersPerPortfolio) ? '' : draft.maxRunningContainersPerPortfolio}
                onChange={event => change({ ...draft, maxRunningContainersPerPortfolio: event.target.valueAsNumber })} />
            </label>
            <p className="lf-admin-field-help">When full, LiveFolio stops the least recently used preview with no active viewers. {draft.allowActiveOverflow ? 'If every preview has active viewers, another may start above this soft limit.' : 'Active previews are not allowed above this limit.'}</p>
          </section>
          <section className="lf-admin-setting-group" aria-labelledby="lf-idle-heading">
            <div className="lf-admin-setting-heading"><span className="lf-admin-setting-number">03</span><div><h3 id="lf-idle-heading">When visitors leave</h3><p>Keep a preview available briefly after its last active viewer leaves.</p></div></div>
            <label className="lf-field"><span className="lf-label">Stop after no active viewers for</span>
              <span className="lf-admin-unit-input"><input className="lf-input" type="number" inputMode="numeric" required min={5} max={10} step={1}
                value={Number.isNaN(draft.idleTimeoutMinutes) ? '' : draft.idleTimeoutMinutes}
                onChange={event => change({ ...draft, idleTimeoutMinutes: event.target.valueAsNumber })} /><span>minutes</span></span>
            </label>
            <p className="lf-admin-field-help">A visitor’s page sends a heartbeat every {draft.heartbeatIntervalSeconds} seconds. Their session expires after {draft.sessionExpirationSeconds} seconds without one. Starting a preview can take up to {draft.startupTimeoutSeconds} seconds.</p>
          </section>
          <div className="lf-admin-actions">
            <button className="lf-btn lf-btn--primary" disabled={!changed} aria-busy={saving}>{saving ? 'Saving…' : 'Save settings'}</button>
            <button className="lf-btn lf-btn--ghost" type="button" disabled={!changed}
              onClick={() => { if (saved) change(saved); }}>Discard changes</button>
          </div>
        </fieldset>
      </form>
    ) : <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm lf-admin-start"
      onClick={() => setAttempt(value => value + 1)}>Retry loading settings</button>}
    {error && <Alert>{error}</Alert>}
    {notice && <Notice>{notice}</Notice>}
  </section>;
}
