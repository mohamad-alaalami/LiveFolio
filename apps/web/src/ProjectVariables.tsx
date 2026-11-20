import React, { useEffect, useState } from 'react';
import { ProjectSecrets } from './ProjectSecrets';

type Variable = { id: number; name: string; value: string };

export function ProjectVariables({ id, token }: { id: string; token: string }) {
  const path = `/api/portfolio/projects/${id}/variables`;
  const [rows, setRows] = useState<Variable[]>();
  const [nextId, setNextId] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const request = new AbortController();
    fetch(path, {
      headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal: request.signal,
    }).then(async response => {
      if (!response.ok) throw new Error();
      const { environmentVariables } = await response.json() as { environmentVariables: Record<string, string> };
      if (request.signal.aborted) return;
      const initial = Object.entries(environmentVariables).map(([name, value], id) => ({ id, name, value }));
      setRows(initial);
      setNextId(initial.length);
    }).catch(() => {
      if (!request.signal.aborted) setError('Could not load project variables.');
    });
    return () => request.abort();
  }, [path, token, attempt]);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!rows || busy) return;
    setNotice('');
    if (new Set(rows.map(row => row.name)).size !== rows.length) {
      setError('Each variable needs a different name.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const response = await fetch(path, {
        method: 'PUT',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ environmentVariables: Object.fromEntries(rows.map(row => [row.name, row.value])) }),
      });
      if (!response.ok) throw new Error();
      setNotice('Variables saved. They are applied the next time you publish.');
    } catch {
      setError('Could not save variables. Your edits are still here.');
    } finally {
      setBusy(false);
    }
  }

  function edit(id: number, patch: Partial<Pick<Variable, 'name' | 'value'>>) {
    setNotice('');
    setError('');
    setRows(previous => previous?.map(row => row.id === id ? { ...row, ...patch } : row));
  }

  return <section className="project-deployment" aria-label="Project variables">
    <h3>Project variables</h3>
    <p>Use this for non-secret settings like NODE_ENV. Put credentials in Project secrets below.</p>
    {rows ? <form onSubmit={save}>
      <fieldset className="record-controls" disabled={busy}>
        {rows.map((row, index) => <fieldset className="record-entry" key={row.id}>
          <legend>Variable {index + 1}</legend>
          <label>Name<input required pattern="[A-Z_][A-Z0-9_]*" maxLength={128}
            value={row.name} onChange={event => edit(row.id, { name: event.target.value })} /></label>
          <label>Value<textarea maxLength={4096}
            value={row.value} onChange={event => edit(row.id, { value: event.target.value })} /></label>
          <button type="button" onClick={() => {
            setNotice('');
            setError('');
            setRows(previous => previous?.filter(item => item.id !== row.id));
          }}>Remove variable</button>
        </fieldset>)}
        <div className="record-actions">
          <button type="button" className="button button-outline" disabled={rows.length >= 100} onClick={() => {
            setNotice('');
            setError('');
            setRows([...rows, { id: nextId, name: '', value: '' }]);
            setNextId(nextId + 1);
          }}>Add variable</button>
          <button className="button button-primary">{busy ? 'Saving…' : 'Save variables'}</button>
        </div>
      </fieldset>
    </form> : error ? <button type="button" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry loading variables</button> : <p role="status">Loading variables…</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    <ProjectSecrets id={id} token={token} />
  </section>;
}
