import React, { useEffect, useState } from 'react';
import { usePublicPreview } from './PublicProjectPreview';
import { PortfolioTemplate, type PortfolioContent } from './PortfolioTemplate';
import { portfolioDataUrl } from './publishedData.js';

export function publishedLabel(path: string, hostname: string, suffix = '') {
  const host = hostname.toLowerCase().replace(/\.$/, '');
  const domain = suffix.trim().toLowerCase().replace(/\.$/, '');
  const candidate = domain && host.endsWith('.' + domain)
    ? host.slice(0, -(domain.length + 1))
    : /^\/p(?:\/|$)/.test(path) ? path.replace(/^\/p\/?|\/$/g, '') : null;

  if (candidate === null) return null;
  // An invalid public address still opens the unavailable page, without a lookup.
  return /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/.test(candidate) ? candidate : '';
}

function staticBase(): string {
  return import.meta.env.VITE_PUBLISHED_BASE || '';
}

export function PublicPortfolio({ label }: { label: string }) {
  const [content, setContent] = useState<PortfolioContent>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const preview = usePublicPreview(
    label, content?.name?.trim() || label, Boolean(content?.projects?.some(project => project.canLaunch)),
  );
  const unavailable = label === '' || error === 'unavailable';

  useEffect(() => {
    if (!label) return;
    const controller = new AbortController();
    fetch(portfolioDataUrl(label, staticBase()), {
      signal: controller.signal,
      // Static files are cached by the CDN; the API answer is never stored.
      cache: staticBase() ? 'default' : 'no-store',
    }).then(async response => {
      // A missing or unpublished static file is a private-bucket 403 or 404.
      if (response.status === 404 || response.status === 403 || response.status === 422) {
        if (!controller.signal.aborted) setError('unavailable');
        return;
      }
      if (!response.ok) throw new Error();
      const snapshot: PortfolioContent = await response.json();
      if (!controller.signal.aborted) setContent(snapshot);
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not load the portfolio. Try again.');
    });
    return () => controller.abort();
  }, [label, attempt]);

  return <main id="main" className="shell public-portfolio">
    {content ? <PortfolioTemplate content={content} projectAction={project => project.canLaunch ? (
      <button type="button" className="button button-primary" onClick={() => preview.open(project)}
        aria-label={`Launch ${project.name || 'project'}`}>Launch</button>
    ) : null} /> : unavailable ? (
      <h1>This portfolio is unavailable.</h1>
    ) : error ? <>
      <p role="alert">{error}</p>
      <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>Try again</button>
    </> : <p role="status">Loading portfolio…</p>}
    {preview.dialog}
  </main>;
}
