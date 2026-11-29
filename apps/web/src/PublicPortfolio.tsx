import React, { useEffect, useMemo, useRef, useState } from 'react';
import { PortfolioTemplate, type PortfolioContent } from './PortfolioTemplate';
import { PublicProjectPage, type Configuration, type PageLink } from './ProjectPage';
import { usePublicPreview } from './PublicProjectPreview';
import { projectForSlug, projectSlugs } from './projectRoutes';
import { publicProjectUrl } from './Publication';
import { portfolioDataUrl } from './publishedData.js';
import { ChatWidget } from './Chat';

const labelPattern = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/;

// A public address is a portfolio (<label>) and optionally one of its live projects:
// <label>.<suffix>/<project> with a domain, /p/<label>/<project> without one.
export function publishedRoute(path: string, hostname: string, suffix = '') {
  const host = hostname.toLowerCase().replace(/\.$/, '');
  const domain = suffix.trim().toLowerCase().replace(/\.$/, '');
  let candidate: string;
  let rest: string;
  if (domain && host.endsWith('.' + domain)) {
    candidate = host.slice(0, -(domain.length + 1));
    rest = path;
  } else if (/^\/p(?:\/|$)/.test(path)) {
    const [first = '', ...others] = path.replace(/^\/p\/?/, '').split('/');
    candidate = first;
    rest = others.join('/');
  } else {
    return null;
  }
  const project = rest.replace(/^\/+|\/+$/g, '');
  // An invalid public address still opens the unavailable page, without a lookup.
  return { label: labelPattern.test(candidate) ? candidate : '', project: project || null };
}

export function publishedLabel(path: string, hostname: string, suffix = '') {
  return publishedRoute(path, hostname, suffix)?.label ?? null;
}

export function PublicPortfolio({ label, project = null }: { label: string; project?: string | null }) {
  const viewId = useRef(crypto.randomUUID());
  const [content, setContent] = useState<PortfolioContent>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [configuration, setConfiguration] = useState<Configuration>();
  const [configurationError, setConfigurationError] = useState(false);
  const unavailable = label === '' || error === 'unavailable';

  useEffect(() => {
    if (!content?.projects?.some(item => item.canLaunch)) return;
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

  if (content) return <PublishedPortfolioContent content={content} label={label} project={project}
    refresh={setAttempt} configuration={configuration} configurationError={configurationError} />;
  return <main id="main" className="shell public-portfolio">
    {unavailable ? <h1>This portfolio is unavailable.</h1> : error ? <>
      <p role="alert">{error}</p>
      <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>Try again</button>
    </> : <p role="status">Loading portfolio…</p>}
  </main>;
}

function plainClick(event: React.MouseEvent<HTMLAnchorElement>) {
  return !event.defaultPrevented && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

// The main page and the project pages are one app: moving between them keeps the visitor
// session (and its warm projects) and the browser's back button still works.
export function PublishedPortfolioContent({ content, label, project = null, refresh, configuration, configurationError }: {
  content: PortfolioContent;
  label: string;
  project?: string | null;
  refresh: React.Dispatch<React.SetStateAction<number>>;
  configuration?: Configuration;
  configurationError?: boolean;
}) {
  const [slug, setSlug] = useState<string | null>(project);
  const slugs = useMemo(() => projectSlugs(content.projects), [content.projects]);
  const runnable = Boolean(configuration && configuration.activationMode !== 'DISABLED'
    && content.projects?.some(item => item.canLaunch));
  const preview = usePublicPreview(label, runnable);

  useEffect(() => {
    history.scrollRestoration = 'manual';
    history.replaceState({ ...history.state, project }, '');
    const onPop = (event: PopStateEvent) => {
      setSlug(event.state?.project ?? null);
      requestAnimationFrame(() => window.scrollTo(0, event.state?.scroll ?? 0));
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  function link(key: string, next: string | null, text: string): PageLink {
    return {
      key, label: text, href: publicProjectUrl(label, next),
      onClick: event => {
        if (!plainClick(event)) return;
        event.preventDefault();
        history.replaceState({ ...history.state, scroll: window.scrollY }, '');
        history.pushState({ project: next, scroll: 0 }, '', event.currentTarget.href);
        setSlug(next);
        window.scrollTo(0, 0);
      },
    };
  }

  if (slug !== null) {
    const current = projectForSlug(content.projects, slug);
    const others = (content.projects ?? []).filter(item => item.id !== current?.id && slugs.has(item.id))
      .map(item => link(item.id, slugs.get(item.id)!, item.name?.trim() || 'Project'));
    return <><PublicProjectPage key={slug} project={current} content={content} label={label}
      configuration={configuration} configurationError={configurationError}
      onRetrySettings={() => refresh(value => value + 1)} preview={preview}
      back={link('portfolio', null, 'Back to portfolio')}
      others={[...others, { ...link('portfolio', null, 'Full portfolio'), key: 'full-portfolio' }]} />
      <ChatWidget label={label} content={content} /></>;
  }

  return <main id="main" className="shell public-portfolio">
    <PortfolioTemplate content={content} projectAction={item => {
      const target = slugs.get(item.id);
      if (!target) return null;
      const { href, onClick } = link(item.id, target, '');
      const [text, label] = item.kind === 'live' ? ['View live demo', 'View live demo of'] : ['▶ Watch demo video', 'Watch the demo video of'];
      return <a className="public-demo-jump" href={href} onClick={onClick}
        aria-label={`${label} ${item.name?.trim() || 'this project'}`}>{text}<span aria-hidden="true"> →</span></a>;
    }} />
    <ChatWidget label={label} content={content} />
  </main>;
}
