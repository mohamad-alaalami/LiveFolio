import React, { useEffect, useRef, useState } from 'react';

type Entry = { name: string; value: string };

export function ProjectSecrets({ id, token }: { id: string; token: string }) {
  const path = `/api/portfolio/projects/${id}/secrets`;
  const [rows, setRows] = useState<Entry[]>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const requestId = useRef<string | undefined>(undefined);
  useEffect(() => {
    const controller = new AbortController();
    setRows(undefined);
    setError('');
    setNotice('');
    requestId.current = undefined;
    fetch(path, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error();
        const { names } = await response.json() as { names: string[] };
        if (!controller.signal.aborted) setRows(names.map(name => ({ name, value: '' })));
      }).catch(() => { if (!controller.signal.aborted) setError('Could not load secret names.'); });
    return () => controller.abort();
  }, [path, token, attempt]);

  function edit(next: Entry[]) {
    setRows(next);
    setError('');
    setNotice('');
    requestId.current = undefined;
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!rows || busy) return;
    if (new Set(rows.map(row => row.name)).size !== rows.length) {
      setError('Each secret needs a different name.');
      return;
    }
    requestId.current ??= crypto.randomUUID();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(path, {
        method: 'PUT', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ requestId: requestId.current, values: Object.fromEntries(rows.map(row => [row.name, row.value])) }),
      });
      if (!response.ok) throw new Error();
      setRows(rows.map(row => ({ name: row.name, value: '' })));
      requestId.current = undefined;
      setNotice('Secrets saved. They are applied the next time you publish.');
    } catch {
      setError('Could not save secrets. You can retry without entering them again.');
    } finally { setBusy(false); }
  }

  return <section className="project-deployment" aria-label="Project secrets">
    <h3>Project secrets</h3>
    <p>Saved values are never returned. Saving replaces the secret set, so enter a value for every name you keep.</p>
    {rows ? <form onSubmit={save}>
      <fieldset disabled={busy}>
        {rows.map((row, index) => <fieldset className="record-entry" key={index}>
          <legend>Secret {index + 1}</legend>
          <label>Secret name<input required pattern="[A-Z_][A-Z0-9_]*" maxLength={128} value={row.name}
            onChange={event => edit(rows.map((item, position) => position === index ? { ...item, name: event.target.value } : item))} /></label>
          <label>Secret value<input required type="password" autoComplete="new-password" maxLength={4096} value={row.value}
            onChange={event => edit(rows.map((item, position) => position === index ? { ...item, value: event.target.value } : item))} /></label>
          <button type="button" onClick={() => edit(rows.filter((_, position) => position !== index))}>Remove secret</button>
        </fieldset>)}
        <button type="button" disabled={rows.length >= 100} onClick={() => edit([...rows, { name: '', value: '' }])}>Add secret</button>
        <button type="submit">{busy ? 'Saving…' : 'Save secrets'}</button>
      </fieldset>
    </form> : error ? <button type="button" onClick={() => { setError(''); setAttempt(attempt + 1); }}>Retry loading secrets</button>
      : <p role="status">Loading secret names…</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
