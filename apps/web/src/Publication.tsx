import React, { useEffect, useState } from 'react';
import { PortfolioTemplate, type PortfolioContent } from './PortfolioTemplate';

const publicationPath = '/api/portfolio/publication';

export function publishedLabel(path: string, hostname: string, suffix = '') {
  if (suffix && hostname.endsWith('.' + suffix)) return hostname.slice(0, -(suffix.length + 1));
  if (path.startsWith('/p/')) return path.slice(3);
  return null;
}

export function PublicPortfolio({ label }: { label: string }) {
  const [content, setContent] = useState<PortfolioContent>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/public/portfolios/' + encodeURIComponent(label), {
      signal: controller.signal,
      cache: 'no-store',
    }).then(async response => {
      if (response.status === 404 || response.status === 422) {
        setError('This portfolio is unavailable.');
      } else if (response.ok) {
        setContent(await response.json());
      } else {
        throw new Error();
      }
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not load the portfolio. Try again.');
    });
    return () => controller.abort();
  }, [label, attempt]);

  return <main className="shell public-portfolio">
    {content ? <PortfolioTemplate content={content} /> : error ? <>
      <p role="alert">{error}</p>
      <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>Try again</button>
    </> : <p role="status">Loading portfolio…</p>}
  </main>;
}

export function PublicationControls({ token, pending }: { token: string; pending: boolean }) {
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
    if (!state || busy || (action === 'publish' && pending)) return;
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
      if (!response.ok) throw new Error();
      setState(method === 'DELETE' ? { ...state, published: false, canRollback: false } : await response.json());
      if (action === 'rollback') setNotice('Previous version is live.');
    } catch {
      setError('Could not update publication. Try again.');
    } finally {
      setBusy(false);
    }
  }

  const suffix = import.meta.env.VITE_PORTFOLIO_DOMAIN;
  const publicUrl = state && (suffix ? `https://${state.subdomain}.${suffix}/` : `/p/${state.subdomain}`);
  return <div className="record-actions">
    {state ? <>
      <button type="button" className="button button-primary" disabled={busy || pending}
        onClick={() => change('publish')}>{state.published ? 'Publish changes' : 'Publish'}</button>
      {state.published && <>
        {state.canRollback && <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('rollback')}>Rollback</button>}
        <a href={publicUrl} target="_blank" rel="noreferrer">Open public portfolio</a>
        <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('unpublish')}>Unpublish</button>
      </>}
      <p role="status">{busy ? 'Updating publication…' : pending ? 'Save draft changes before publishing.' :
        notice || (state.published ? 'Published' : 'Unpublished')}</p>
    </> : error ? <button type="button" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry publication status</button> : <p role="status">Checking publication…</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
