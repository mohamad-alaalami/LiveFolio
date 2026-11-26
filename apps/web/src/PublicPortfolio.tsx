import React, { useEffect, useRef, useState } from 'react';
import { InlineProjectPreview } from './PublicProjectPreview';
import { PortfolioTemplate, type PortfolioContent } from './PortfolioTemplate';
import { portfolioDataUrl } from './publishedData.js';

function liveDemoId(projectId: string) { return `live-demo-${projectId}`; }

function safeRepositoryUrl(value?: string | null) {
  try {
    const url = new URL(value ?? '');
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch {
    return undefined;
  }
}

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

export function PublicPortfolio({ label }: { label: string }) {
  const viewId = useRef(crypto.randomUUID());
  const [content, setContent] = useState<PortfolioContent>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [configuration, setConfiguration] = useState<{ activationMode: string; autoStartProjectIds: string[] }>();
  const [configurationError, setConfigurationError] = useState(false);
  const unavailable = label === '' || error === 'unavailable';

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

  useEffect(() => {
    if (!label) return;
    const controller = new AbortController();
    fetch(portfolioDataUrl(label, import.meta.env.VITE_PUBLISHED_BASE || ''), {
      signal: controller.signal,
      cache: import.meta.env.VITE_PUBLISHED_BASE ? 'default' : 'no-store',
    }).then(async response => {
      if (response.status === 404 || response.status === 403 || response.status === 422) {
        if (!controller.signal.aborted) setError('unavailable');
        return;
      }
      if (!response.ok) throw new Error();
      const snapshot: PortfolioContent = await response.json();
      if (!controller.signal.aborted) {
        setContent(snapshot);
        void fetch('/api/public/portfolios/' + encodeURIComponent(label) + '/views', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ requestId: viewId.current }), keepalive: true,
        }).catch(() => undefined);
      }
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not load the portfolio. Try again.');
    });
    return () => controller.abort();
  }, [label, attempt]);

  return <main id="main" className="shell public-portfolio">
    {content ? <PublishedPortfolioContent content={content} label={label} refresh={setAttempt}
      configuration={configuration} configurationError={configurationError} /> : unavailable ? (
      <h1>This portfolio is unavailable.</h1>
    ) : error ? <>
      <p role="alert">{error}</p>
      <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>Try again</button>
    </> : <p role="status">Loading portfolio…</p>}
  </main>;
}

export function PublishedPortfolioContent({ content, label, refresh, configuration, configurationError }: {
  content: PortfolioContent; label: string; refresh: React.Dispatch<React.SetStateAction<number>>;
  configuration?: { activationMode: string; autoStartProjectIds: string[] }; configurationError?: boolean;
}) {
  const liveProjects = content.projects?.filter(project => project.kind === 'live' && project.name?.trim()) ?? [];
  return <>
      <PortfolioTemplate content={content}
        projectAction={project => project.kind === 'live' &&
          <a className="public-demo-jump" href={`#${liveDemoId(project.id)}`}>View live demo</a>} />
      {liveProjects.length > 0 && <section className="public-live-demos" aria-labelledby="public-live-demos-title">
        <h2 id="public-live-demos-title">Live demos</h2>
        <p>Explore the running projects below.</p>
        <div className="public-live-demo-list">{liveProjects.map(project => <article
          key={project.id} id={liveDemoId(project.id)} className="public-live-demo">
          <div className="portfolio-project-heading">
            <h3>{project.name}</h3>
            <span className="public-project-build" data-state={project.canLaunch ? 'IMAGE_READY' : 'UNAVAILABLE'} role="status">
              Live build: {project.canLaunch ? 'Image ready' : 'Unavailable'}
            </span>
          </div>
          {project.description?.trim() && <p>{project.description}</p>}
          {safeRepositoryUrl(project.repositoryUrl) && <a href={safeRepositoryUrl(project.repositoryUrl)}>Repository</a>}
          {project.canLaunch ? configuration
            ? <InlineProjectPreview label={label} portfolioName={content.name?.trim() || label}
                project={project} autoStart={configuration.autoStartProjectIds.includes(project.id)}
                disabled={configuration.activationMode === 'DISABLED'} />
            : configurationError ? <button type="button" onClick={() => refresh(value => value + 1)}>Retry loading preview settings</button>
              : <p role="status">Loading preview settings…</p>
            : <p className="public-preview-wait">The live preview will appear here when its build is ready.</p>}
        </article>)}</div>
      </section>}
    </>;
}
