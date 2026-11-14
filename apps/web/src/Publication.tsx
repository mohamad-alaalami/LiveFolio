import React, { useEffect, useState } from 'react';

const publicationPath = '/api/portfolio/publication';

export function publicPortfolioUrl(subdomain: string) {
  const suffix = import.meta.env.VITE_PORTFOLIO_DOMAIN;
  return suffix ? `https://${subdomain}.${suffix}/` : `/p/${subdomain}`;
}

export function PublicationControls({ token, pending, blocked }: { token: string; pending: boolean; blocked?: string }) {
  const [state, setState] = useState<{ published: boolean; subdomain: string; canRollback: boolean }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch(publicationPath, {
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
      cache: 'no-store',
    }).then(async response => {
      if (!response.ok) throw new Error();
      setState(await response.json());
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not check publication status.');
    });
    return () => controller.abort();
  }, [token, attempt]);

  async function change(action: 'publish' | 'unpublish' | 'rollback') {
    if (!state || busy || (action === 'publish' && (pending || blocked))) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const path = action === 'rollback' ? publicationPath + '/rollback' : publicationPath;
      const method = action === 'unpublish' ? 'DELETE' : 'POST';
      const response = await fetch(path, { method, headers: { Authorization: `Bearer ${token}` } });
      if (action === 'rollback' && response.status === 409) {
        setError('There is no other published version to restore.');
        setAttempt(value => value + 1);
        return;
      }
      if (response.status === 401 || response.status === 403) {
        setError(response.status === 401 ? 'Your session has expired. Sign in again.'
          : 'Publication changes are unavailable while an admin has disabled this portfolio.');
        return;
      }
      if (!response.ok) throw new Error();
      setState(method === 'DELETE' ? { ...state, published: false, canRollback: false } : await response.json());
      if (action === 'rollback') setNotice('Previous version is live.');
    } catch {
      setError('Could not update publication. Try again.');
    } finally {
      setBusy(false);
    }
  }

  const publicUrl = state && publicPortfolioUrl(state.subdomain);
  return <div className="record-actions">
    {state ? <>
      <button type="button" className="button button-primary" disabled={busy || pending || Boolean(blocked)}
        onClick={() => change('publish')}>{state.published ? 'Publish changes' : 'Publish'}</button>
      {state.published && <>
        {state.canRollback && <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('rollback')}>Rollback</button>}
        <a href={publicUrl} target="_blank" rel="noreferrer">Open public portfolio</a>
        <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('unpublish')}>Unpublish</button>
      </>}
      <p role="status">{busy ? 'Updating publication…' : blocked || (pending ? 'Save draft changes before publishing.' :
        notice || (state.published ? 'Published' : 'Unpublished'))}</p>
    </> : error ? <button type="button" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry publication status</button> : <p role="status">Checking publication…</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
