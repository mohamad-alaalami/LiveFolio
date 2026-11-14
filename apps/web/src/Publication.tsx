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
  const [state, setState] = useState<{ published: boolean; subdomain: string }>();
  const [busy, setBusy] = useState(false);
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

  async function change(method: 'POST' | 'DELETE') {
    if (!state || busy || (method === 'POST' && pending)) return;
    setBusy(true);
    setError('');
    try {
      const response = await fetch(publicationPath, { method, headers: { Authorization: `Bearer ${token}` } });
      if (!response.ok) throw new Error();
      setState(method === 'DELETE' ? { ...state, published: false } : await response.json());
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
        onClick={() => change('POST')}>{state.published ? 'Publish changes' : 'Publish'}</button>
      {state.published && <>
        <a href={publicUrl} target="_blank" rel="noreferrer">Open public portfolio</a>
        <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('DELETE')}>Unpublish</button>
      </>}
      <p role="status">{busy ? 'Updating publication…' : pending ? 'Save draft changes before publishing.' :
        state.published ? 'Published' : 'Unpublished'}</p>
    </> : error ? <button type="button" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry publication status</button> : <p role="status">Checking publication…</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
