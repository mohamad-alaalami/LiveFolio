import React, { useEffect, useState } from 'react';
import { InlineProjectPreview } from './PublicProjectPreview';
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
  const [configuration, setConfiguration] = useState<{ activationMode: string; autoStartProjectIds: string[] }>();
  const [configurationError, setConfigurationError] = useState(false);
  useEffect(() => {
    if (!content?.projects?.some(project => project.canLaunch)) return;
    const controller = new AbortController();
    setConfigurationError(false);
    fetch('/api/public/portfolios/' + encodeURIComponent(label) + '/preview/configuration', {
      cache: 'no-store', signal: controller.signal,
    }).then(async response => {
      if (!response.ok) throw new Error();
      const value = await response.json();
      if (!controller.signal.aborted) setConfiguration(value);
    }).catch(() => { if (!controller.signal.aborted) setConfigurationError(true); });
    return () => controller.abort();
  }, [content, label, attempt]);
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
      configuration ? <InlineProjectPreview key={project.id} label={label} project={project}
        portfolioName={content.name?.trim() || label}
        autoStart={configuration.autoStartProjectIds.includes(project.id)}
        disabled={configuration.activationMode === 'DISABLED'} /> : configurationError ?
        <button type="button" onClick={() => setAttempt(value => value + 1)}>Retry loading preview settings</button>
        : <p role="status">Loading preview settings…</p>
    ) : null} /> : unavailable ? (
      <h1>This portfolio is unavailable.</h1>
    ) : error ? <>
      <p role="alert">{error}</p>
      <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>Try again</button>
    </> : <p role="status">Loading portfolio…</p>}
  </main>;
}
