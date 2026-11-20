import React, { useState } from 'react';

type Report = {
  state: 'available' | 'not_configured' | 'unavailable';
  build: { state: string | null; updatedAt: string | null; failureReason: string | null; hasWorkingImage: boolean };
  lines: { timestamp: number; stream: string; message: string }[];
  truncated: boolean;
};

// A developer's own project: latest build result and recent container output. The server
// decides what may be read; another developer's project answers "not found".
export function ProjectDiagnostics({ id, token }: { id: string; token: string }) {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`/api/portfolio/projects/${id}/diagnostics?minutes=60&limit=100`, {
        headers: { Authorization: `Bearer ${token}` }, cache: 'no-store',
      });
      if (response.status === 429) throw new Error('Too many requests. Try again in a minute.');
      if (!response.ok) throw new Error('Could not load diagnostics.');
      setReport(await response.json());
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <details className="project-diagnostics">
    <summary>Build result and logs</summary>
    <button type="button" disabled={busy} onClick={() => void load()}>{report ? 'Refresh' : 'Load'}</button>
    {error && <p role="alert">{error}</p>}
    {report && <>
      <p>Latest build: {report.build.state ?? 'none yet'}
        {report.build.hasWorkingImage ? ' · a working image exists' : ' · no working image yet'}</p>
      {report.build.failureReason && <p role="alert">Why it failed: {report.build.failureReason}</p>}
      {report.state !== 'available' ? <p role="status">Logs are not available right now.</p>
        : report.lines.length === 0 ? <p>No output from this project in the last hour.</p> : <ul className="admin-log-lines">
          {report.lines.map((line, index) => <li key={index}>
            <time dateTime={new Date(line.timestamp).toISOString()}>{new Date(line.timestamp).toLocaleTimeString()}</time>
            {' '}{line.message}
          </li>)}
        </ul>}
      <p><small>Likely secrets are masked, which is best effort. Never print secrets in your project.</small></p>
    </>}
  </details>;
}
