import React, { useEffect, useRef, useState } from 'react';
import { usePublicPreview } from './PublicProjectPreview';
import { PortfolioTemplate, type PortfolioContent } from './PortfolioTemplate';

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
  const unavailable = label === '' || error === 'unavailable';

  useEffect(() => {
    if (!label) return;
    const controller = new AbortController();
    fetch('/api/public/portfolios/' + encodeURIComponent(label), {
      signal: controller.signal,
      cache: 'no-store',
    }).then(async response => {
      if (response.status === 404 || response.status === 422) {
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
    {content ? <PublishedPortfolioContent content={content} label={label} refresh={setAttempt} /> : unavailable ? (
      <h1>This portfolio is unavailable.</h1>
    ) : error ? <>
      <p role="alert">{error}</p>
      <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>Try again</button>
    </> : <p role="status">Loading portfolio…</p>}
  </main>;
}

export function PublishedPortfolioContent({ content, label, refresh }: {
  content: PortfolioContent; label: string; refresh: React.Dispatch<React.SetStateAction<number>>;
}) {
  const liveProjects = content.projects?.filter(project => project.kind === 'live' && project.name?.trim()) ?? [];
  return <>
      <PortfolioTemplate content={content}
        projectAction={project => project.kind === 'live' &&
          <a className="public-demo-jump" href={`#${liveDemoId(project.id)}`}>View live demo</a>} />
      {liveProjects.length > 0 && <section className="public-live-demos" aria-labelledby="public-live-demos-title">
        <h2 id="public-live-demos-title">Live demos</h2>
        <p>Explore the running projects below.</p>
        <div className="public-live-demo-list">{liveProjects.map((project, index) => <article
          key={project.id} id={liveDemoId(project.id)} className="public-live-demo">
          <div className="portfolio-project-heading">
            <h3>{project.name}</h3>
            <PublicBuildStatus label={label} project={project} refresh={refresh} />
          </div>
          {project.description?.trim() && <p>{project.description}</p>}
          {safeRepositoryUrl(project.repositoryUrl) && <a href={safeRepositoryUrl(project.repositoryUrl)}>Repository</a>}
          <InlineProjectPreview label={label} portfolioName={content.name?.trim() || label}
            project={project} index={index} />
        </article>)}</div>
      </section>}
    </>;
}

type PublicProject = NonNullable<PortfolioContent['projects']>[number];

function PublicBuildStatus({ label, project, refresh }: {
  label: string; project: PublicProject; refresh: React.Dispatch<React.SetStateAction<number>>;
}) {
  const [state, setState] = useState<string | null>();
  const requested = useRef(false);
  useEffect(() => {
    let active = true;
    async function check() {
      try {
        const response = await fetch(`/api/public/portfolios/${encodeURIComponent(label)}/projects/${encodeURIComponent(project.id)}/build`, {
          cache: 'no-store',
        });
        if (!response.ok) throw new Error();
        const result = await response.json() as { state: string | null };
        if (!active) return;
        setState(result.state);
        if (result.state === 'IMAGE_READY' && !project.canLaunch && !requested.current) {
          requested.current = true;
          refresh(value => value + 1);
        }
      } catch {
        if (active) setState('UNAVAILABLE');
      }
    }
    void check();
    const timer = window.setInterval(check, 10000);
    return () => { active = false; window.clearInterval(timer); };
  }, [label, project.id, project.canLaunch, refresh]);
  const text = state === 'IMAGE_READY' ? 'Image ready'
    : state === 'BUILDING' ? 'Building'
      : state === 'QUEUED' || state === 'SUBMITTING' ? 'Build queued'
        : state === 'VALIDATING' ? 'Checking repository'
          : state === 'FAILED' ? 'Build failed'
            : state === 'UNAVAILABLE' ? 'Build status unavailable' : 'Waiting for build';
  return <span className="public-project-build" data-state={state ?? 'NONE'} role="status">Live build: {text}</span>;
}

function InlineProjectPreview({ label, portfolioName, project, index }: {
  label: string; portfolioName: string; project: PublicProject; index: number;
}) {
  const enabled = Boolean(project.canLaunch);
  const preview = usePublicPreview(label, portfolioName, enabled, true);
  const didAutoOpen = useRef(false);
  const session = preview.session;
  const limit = session?.activationMode === 'PREWARM_ALL' ? session.maxRunningContainersPerPortfolio
    : session?.activationMode === 'PREWARM_FIRST_N'
      ? Math.min(session.prewarmProjectCount, session.maxRunningContainersPerPortfolio) : 0;
  const automatic = enabled && index < limit;

  useEffect(() => {
    if (automatic && !didAutoOpen.current) {
      didAutoOpen.current = true;
      preview.open({ id: project.id, name: project.name });
    }
  }, [automatic, project.id, project.name, preview.open]);

  useEffect(() => {
    if (!enabled || session) return;
    const timer = window.setInterval(() => { void preview.retryVisit(); }, 10000);
    return () => window.clearInterval(timer);
  }, [enabled, label, project.id, session?.visitorSessionId]);

  if (!enabled) return <p className="public-preview-wait">The live preview will appear here when its build is ready.</p>;
  if (!session) return <p className="public-preview-wait" role="status">Preparing the live preview address…</p>;
  if (session.activationMode === 'DISABLED') return <p className="public-preview-wait">Live previews are currently disabled.</p>;
  return <div className="public-project-embed">
    {preview.dialog || <button type="button" className="button button-primary" onClick={() => preview.open({ id: project.id, name: project.name })}>
        Show live project
      </button>}
  </div>;
}
