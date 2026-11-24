import React, { useEffect, useState } from 'react';
import { ProjectSecrets } from './ProjectSecrets';
import { Icon } from './ui/Icon';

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
      setNotice('Variables saved for the next Deploy or Redeploy.');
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

  return <section className="lf-vars" aria-label="Project variables">
    <h4 className="lf-vars-title">Project variables</h4>
    <p className="lf-hint">Use this for non-secret settings like NODE_ENV. Put credentials in Project secrets below.</p>
    {rows ? <form onSubmit={save}>
      <fieldset className="lf-vars-fieldset" disabled={busy}>
        {rows.length > 0 && <ul className="lf-vars-list">
          {rows.map((row, index) => <li key={row.id}>
            <fieldset className="lf-var-row">
              <legend className="lf-visually-hidden">Variable {index + 1}</legend>
              <label className="lf-field"><span className="lf-label">Name</span>
                <input className="lf-input lf-input--code" required pattern="[A-Z_][A-Z0-9_]*" maxLength={128}
                  placeholder="NODE_ENV" autoCapitalize="characters" autoComplete="off" spellCheck={false}
                  value={row.name} onChange={event => edit(row.id, { name: event.target.value })} /></label>
              <label className="lf-field"><span className="lf-label">Value</span>
                <textarea className="lf-textarea lf-input--code" maxLength={4096} rows={1} spellCheck={false}
                  value={row.value} onChange={event => edit(row.id, { value: event.target.value })} /></label>
              <button type="button" className="lf-icon-btn" data-tone="danger" aria-label="Remove variable" title="Remove variable" onClick={() => {
                setNotice('');
                setError('');
                setRows(previous => previous?.filter(item => item.id !== row.id));
              }}><Icon name="close" /></button>
            </fieldset>
          </li>)}
        </ul>}
        <div className="lf-row-actions">
          <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={rows.length >= 100} onClick={() => {
            setNotice('');
            setError('');
            setRows([...rows, { id: nextId, name: '', value: '' }]);
            setNextId(nextId + 1);
          }}><Icon name="plus" size={14} />Add variable</button>
          <button className="lf-btn lf-btn--primary lf-btn--sm" aria-busy={busy}>{busy ? 'Saving…' : 'Save variables'}</button>
        </div>
      </fieldset>
    </form> : error ? <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry loading variables</button> : <p role="status" className="lf-sync-line lf-hint"><span className="lf-signal-dot" data-active="true" />Loading variables…</p>}
    {error && <p role="alert" className="lf-error"><Icon name="alert" />{error}</p>}
    <ProjectSecrets id={id} token={token} />
    {notice && <p role="status" className="lf-sync-line lf-hint"><Icon name="check" />{notice}</p>}
  </section>;
}
