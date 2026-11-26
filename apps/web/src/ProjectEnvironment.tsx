import React, { useEffect, useRef, useState } from 'react';
import { Icon } from './ui/Icon';

type EnvironmentRow = { id: number; name: string; value: string };

export function ProjectEnvironment({ id, token }: { id: string; token: string }) {
  const path = `/api/portfolio/projects/${id}/environment`;
  const [rows, setRows] = useState<EnvironmentRow[]>();
  const [nextId, setNextId] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const requestId = useRef<string | undefined>(undefined);

  useEffect(() => {
    const controller = new AbortController();
    setRows(undefined);
    setError('');
    setNotice('');
    requestId.current = undefined;
    fetch(path, {
      headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal: controller.signal,
    }).then(async response => {
      if (!response.ok) throw new Error();
      const { names, legacyVariables } = await response.json() as {
        names: string[]; legacyVariables: Record<string, string>;
      };
      if (controller.signal.aborted) return;
      const legacy = Object.entries(legacyVariables).filter(([name]) => !names.includes(name));
      setRows([...names.map((name, id) => ({ id, name, value: '' })),
        ...legacy.map(([name, value], index) => ({ id: names.length + index, name, value }))]);
      setNextId(names.length + legacy.length);
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not load environment variables.');
    });
    return () => controller.abort();
  }, [path, token, attempt]);

  function edit(next: EnvironmentRow[]) {
    setRows(next);
    setError('');
    setNotice('');
    requestId.current = undefined;
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!rows || busy) return;
    if (new Set(rows.map(row => row.name)).size !== rows.length) {
      setError('Each environment variable needs a different name.');
      return;
    }
    requestId.current ??= crypto.randomUUID();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(path, {
        method: 'PUT',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          requestId: requestId.current,
          values: Object.fromEntries(rows.map(row => [row.name, row.value])),
        }),
      });
      if (!response.ok) throw new Error();
      setRows(rows.map(row => ({ ...row, value: '' })));
      requestId.current = undefined;
      setNotice('Environment variables saved. Publish changes to build the updated project.');
    } catch {
      setError('Could not save environment variables. Your entries are still here so you can retry.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="lf-vars lf-environment" aria-label="Project environment variables">
    <h4>Environment variables</h4>
    <p className="lf-hint">All values, including database URLs and API keys, are stored in AWS Secrets Manager. Saved protected values are not shown again. To change the set, re-enter each protected value you want to keep. Publish changes to build the updated project.</p>
    {rows ? <form onSubmit={save}>
      <fieldset className="lf-vars-fieldset" disabled={busy}>
        {rows.length > 0 && <ul className="lf-vars-list">
          {rows.map((row, index) => <li key={row.id}>
            <fieldset className="lf-var-row">
              <legend className="lf-visually-hidden">Environment variable {index + 1}</legend>
              <label className="lf-field"><span className="lf-label">Name</span>
                <input className="lf-input lf-input--code" required pattern="[A-Z_][A-Z0-9_]*" maxLength={128}
                  placeholder="DATABASE_URL" autoCapitalize="characters" autoComplete="off" spellCheck={false}
                  value={row.name} onChange={event => edit(rows.map(item => item.id === row.id ? { ...item, name: event.target.value } : item))} /></label>
              <label className="lf-field"><span className="lf-label">Value</span>
                <input className="lf-input lf-input--code" required type="password" autoComplete="new-password" maxLength={4096}
                  value={row.value} onChange={event => edit(rows.map(item => item.id === row.id ? { ...item, value: event.target.value } : item))} /></label>
              <button type="button" className="lf-icon-btn" data-tone="danger" aria-label={`Remove environment variable ${row.name || index + 1}`}
                onClick={() => edit(rows.filter(item => item.id !== row.id))}><Icon name="close" /></button>
            </fieldset>
          </li>)}
        </ul>}
        <div className="lf-row-actions">
          <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={rows.length >= 100}
            onClick={() => { edit([...rows, { id: nextId, name: '', value: '' }]); setNextId(nextId + 1); }}>
            <Icon name="plus" size={14} />Add environment variable
          </button>
          <button className="lf-btn lf-btn--primary lf-btn--sm" aria-busy={busy}>{busy ? 'Saving…' : rows.length ? 'Save environment variables' : 'Remove all environment variables'}</button>
        </div>
      </fieldset>
    </form> : error ? <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={() => {
      setError(''); setAttempt(value => value + 1);
    }}>Retry loading environment variables</button> : <p role="status" className="lf-sync-line lf-hint">Loading environment variables…</p>}
    {error && <p role="alert" className="lf-error"><Icon name="alert" />{error}</p>}
    {notice && <p role="status" className="lf-sync-line lf-hint"><Icon name="check" />{notice}</p>}
  </section>;
}
