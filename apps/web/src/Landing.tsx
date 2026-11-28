import React, { useEffect, useId, useRef, useState, type MouseEvent } from 'react';
import { adminSection } from './adminNavigation.js';
import { AdminDashboard } from './AdminDashboard';
import { OwnerDashboard } from './OwnerDashboard';
import { PortfolioEntry } from './PortfolioEntry';
import { useAccount } from './useAccount';
import { BrandMark, Icon } from './ui/Icon';
import { studioHeaderSlotId } from './studio/sections';

const domain = import.meta.env.VITE_PORTFOLIO_DOMAIN || 'livefolio.site';

const examples = [
  {
    id: 'maya',
    name: 'Maya Chen',
    initials: 'MC',
    role: 'Full-stack developer',
    summary: 'I build tools that make complex work feel simple.',
    project: 'Orbit',
    detail: 'A shared workspace for planning and tracking product releases.',
    stack: ['React', 'FastAPI', 'PostgreSQL'],
    live: true,
    theme: 'plum',
    caption: 'Maya leads with a live project visitors can launch from the page.',
  },
  {
    id: 'alex',
    name: 'Alex Rivera',
    initials: 'AR',
    role: 'Creative developer',
    summary: 'I build simple interfaces for exploring data.',
    project: 'Fieldnote',
    detail: 'A visual notebook for collecting and mapping field observations.',
    stack: ['TypeScript', 'Python', 'MapLibre'],
    live: false,
    theme: 'mint',
    caption: 'Alex opens with a visual project and a demo video.',
  },
] as const;

const steps = [
  {
    title: 'Shape your story',
    detail: 'Add your profile, projects, experience, and skills. The preview redraws as you type, and every change saves to a private draft.',
    artifact: <><span className="lf-signal-dot" data-active="true" />All changes saved</>,
  },
  {
    title: 'Bring projects to life',
    detail: 'Point a live project at a public GitHub repository with a Dockerfile. LiveFolio builds it when you choose Deploy.',
    artifact: <><Icon name="container" size={14} /><span className="lf-code">github.com/you/app</span></>,
  },
  {
    title: 'Share one link',
    detail: 'Publish to your own address. Visitors read your story and launch live projects right in the browser.',
    artifact: <><Icon name="globe" size={14} /><span className="lf-code">you.{domain}</span></>,
  },
];

function OrbitArt() {
  return (
    <span className="lf-orbit" aria-hidden="true">
      <span className="lf-orbit-ring lf-orbit-ring--a" />
      <span className="lf-orbit-ring lf-orbit-ring--b" />
      <span className="lf-orbit-core" />
    </span>
  );
}

function HeroStudio() {
  return (
    <div className="lf-hero-stage" role="img"
      aria-label="A LiveFolio portfolio in the studio: a live project finishes building and starts running.">
      <div className="lf-hs-window">
        <div className="lf-hs-bar"><Icon name="lock" size={11} /><span>maya.{domain}</span></div>
        <div className="lf-hs-page">
          <div className="lf-hs-profile">
            <span className="lf-hs-avatar">MC</span>
            <span><strong>Maya Chen</strong><span>Full-stack developer</span></span>
          </div>
          <p className="lf-hs-about">I build tools that make complex work feel simple.</p>
          <div className="lf-hs-project">
            <div className="lf-hs-art">
              <OrbitArt />
              <span className="lf-hs-running"><span className="lf-signal-dot" data-active="true" />Running</span>
            </div>
            <div className="lf-hs-project-copy">
              <span><strong>Orbit</strong><span>Release planning for product teams</span></span>
              <span className="lf-hs-launch"><Icon name="play" size={11} />Launch</span>
            </div>
          </div>
        </div>
      </div>
      <div className="lf-hs-pipeline">
        <p className="lf-hs-pipeline-title"><Icon name="container" size={14} />Live build</p>
        <ol>
          {['Queue', 'Validate', 'Build', 'Ready'].map(step => <li key={step}><span /><em>{step}</em></li>)}
        </ol>
      </div>
      <div className="lf-hs-guide">
        <p className="lf-hs-guide-title"><span className="lf-signal-dot" />Next steps</p>
        <p>Add a demo video to Orbit</p>
      </div>
    </div>
  );
}

function ExamplePortfolio({ example }: { example: typeof examples[number] }) {
  return (
    <figure className="lf-example" data-theme={example.theme}>
      <div className="lf-example-window">
        <div className="lf-example-bar"><Icon name="lock" size={11} /><span>{example.id}.{domain}</span></div>
        <div className="lf-example-page">
          <div className="lf-example-profile">
            <span className="lf-example-avatar" aria-hidden="true">{example.initials}</span>
            <span><strong>{example.name}</strong><span>{example.role}</span></span>
          </div>
          <p className="lf-example-summary">{example.summary}</p>
          <div className="lf-example-project">
            <div className="lf-example-art">{example.theme === 'mint'
              ? <span className="lf-contour" aria-hidden="true"><i /><i /><i /><i /><span className="lf-contour-pin" /></span>
              : <OrbitArt />}</div>
            <div className="lf-example-project-copy">
              <p className="lf-example-project-title">
                <strong>{example.project}</strong>
                {example.live
                  ? <span className="lf-badge" data-tone="signal"><Icon name="play" size={10} />Launch</span>
                  : <span className="lf-badge"><Icon name="video" size={12} />Demo</span>}
              </p>
              <p>{example.detail}</p>
              <ul className="lf-example-stack" aria-label="Built with">
                {example.stack.map(item => <li key={item}>{item}</li>)}
              </ul>
            </div>
          </div>
        </div>
      </div>
      <figcaption>{example.caption}</figcaption>
    </figure>
  );
}

export function App() {
  const [path, setPath] = useState(() => typeof window === 'undefined' ? '/' : window.location.pathname);
  const [routeKey, setRouteKey] = useState(() => typeof window === 'undefined' ? '/' : window.location.pathname + window.location.search);
  const [showHome, setShowHome] = useState(() => typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('home'));
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenu = useRef<HTMLDivElement>(null);
  const accountButton = useRef<HTMLButtonElement>(null);
  const accountMenuId = useId();
  const section = adminSection(path);

  useEffect(() => {
    const update = () => {
      setPath(window.location.pathname);
      setRouteKey(window.location.pathname + window.location.search);
      setShowHome(new URLSearchParams(window.location.search).has('home'));
    };
    window.addEventListener('popstate', update);
    return () => window.removeEventListener('popstate', update);
  }, []);

  useEffect(() => {
    if (!accountMenuOpen) return;
    function dismissOutside(event: PointerEvent) {
      if (!accountMenu.current?.contains(event.target as Node)) setAccountMenuOpen(false);
    }
    function dismissEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setAccountMenuOpen(false);
        accountButton.current?.focus();
      }
    }
    document.addEventListener('pointerdown', dismissOutside);
    document.addEventListener('keydown', dismissEscape);
    return () => {
      document.removeEventListener('pointerdown', dismissOutside);
      document.removeEventListener('keydown', dismissEscape);
    };
  }, [accountMenuOpen]);

  function navigate(to: string, replace = false) {
    if (window.location.pathname + window.location.search !== to) {
      window.history[replace ? 'replaceState' : 'pushState'](null, '', to);
      setPath(window.location.pathname);
      setRouteKey(window.location.pathname + window.location.search);
      setShowHome(new URLSearchParams(window.location.search).has('home'));
    }
    setAccountMenuOpen(false);
    window.scrollTo(0, 0);
  }

  function follow(event: MouseEvent<HTMLAnchorElement>, to: string) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(to);
  }

  const { session, message, busy, start, logout } = useAccount(navigate);
  const authenticating = !session && busy;
  const landing = !section && path !== '/dashboard' && (showHome || (!session && !authenticating));
  const homeUrl = session ? '/?home' : '/';
  const editing = Boolean(session) && !showHome && !section && path !== '/dashboard';

  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <header className={landing ? 'lf-header' : 'lf-header lf-header--app'}>
        <a className="lf-wordmark" href={homeUrl} onClick={event => follow(event, homeUrl)} aria-label="LiveFolio home" translate="no">
          <BrandMark />
          LiveFolio
        </a>
        {landing && <nav className="lf-site-nav" aria-label="Main navigation">
          <a href="#how-it-works">How it works</a>
          <a href="#examples">Examples</a>
        </nav>}
        {editing && <div id={studioHeaderSlotId} className="lf-header-studio" />}
        <div className="lf-header-actions">
          {session ? (
            <div className="lf-account-menu" ref={accountMenu}>
              <button ref={accountButton} type="button" className="lf-account-trigger" aria-label="Account options"
                aria-expanded={accountMenuOpen} aria-controls={accountMenuOpen ? accountMenuId : undefined}
                onClick={() => setAccountMenuOpen(open => !open)}><Icon name="profile" size={21} /></button>
              {accountMenuOpen && <div id={accountMenuId} className="lf-account-popover" aria-label="Account options">
                <span className="lf-account-role">{session.role === 'admin' ? 'Admin account' : 'Developer account'}</span>
                <a href={session.role === 'admin' ? '/admin' : '/dashboard'}
                  onClick={event => follow(event, session.role === 'admin' ? '/admin' : '/dashboard')}>
                  <Icon name="profile" size={16} />Profile dashboard</a>
                {session.role === 'admin' && <a href="/dashboard" onClick={event => follow(event, '/dashboard')}>
                  <Icon name="overview" size={16} />My portfolio activity</a>}
                <a href="/?section=profile" onClick={event => follow(event, '/?section=profile')}>
                  <Icon name="edit" size={16} />Edit my portfolio</a>
                <button type="button" className="lf-account-logout" onClick={() => { setAccountMenuOpen(false); logout(); }}>
                  <Icon name="logout" size={16} />Log out</button>
              </div>}
            </div>
          ) : !section && !authenticating && (
            <>
              <button className="lf-btn lf-btn--ghost" disabled={busy} onClick={() => start('login')}>Log in</button>
              <button className="lf-btn lf-btn--primary" disabled={busy} onClick={() => start('signup')}>Start now</button>
            </>
          )}
        </div>
      </header>

      {authenticating ? (
        <main id="main" className="lf-surface lf-entry">
          <section className="lf-entry-state lf-entry-loading">
            <p role="status" className="lf-sync-line"><span className="lf-signal-dot" data-active="true" />Signing you in…</p>
          </section>
        </main>
      ) : section ? (
        session?.role === 'admin' ? <AdminDashboard key={session.subject} token={session.accessToken} section={section} follow={follow} />
          : <main id="main" className="lf-surface lf-admin-gate">
            <div className="lf-gate-card">
              <span className="lf-gate-icon" aria-hidden="true"><Icon name="lock" size={20} /></span>
              <h1 className="lf-gate-title">Admin dashboard</h1>
              {session ? <>
                <p role="alert" className="lf-gate-text">This session does not have admin access. If your account was just made an admin, sign in again to update it.</p>
                <button className="lf-btn lf-btn--primary" disabled={busy} onClick={() => start('login')}>Sign in again</button>
                <a className="lf-btn lf-btn--secondary" href="/" onClick={event => follow(event, '/')}>Go to my portfolio</a>
              </> : <>
                <p role="status" className="lf-gate-text">{busy ? 'Connecting to Cognito…' : message || 'Sign in with an admin account to continue.'}</p>
                <button className="lf-btn lf-btn--primary lf-btn--lg" disabled={busy} aria-busy={busy} onClick={() => start('login')}>Admin sign-in</button>
              </>}
            </div>
          </main>
      ) : path === '/dashboard' ? session
        ? <OwnerDashboard key={session.subject} token={session.accessToken} follow={follow} />
        : <main id="main" className="lf-surface lf-admin-gate"><div className="lf-gate-card">
          <h1 className="lf-gate-title">Profile dashboard</h1>
          <p className="lf-gate-text">{message || 'Sign in to see your portfolio activity.'}</p>
          <button className="lf-btn lf-btn--primary" disabled={busy} onClick={() => start('login')}>Sign in</button>
        </div></main>
        : session && !showHome ? <PortfolioEntry key={`${session.subject}:${routeKey}`} accessToken={session.accessToken} /> : <main id="main" className="lf-surface lf-landing">
        {(message || busy) && <p className="lf-account-status" role="status">
          {busy ? <><span className="lf-signal-dot" data-active="true" />Connecting to Cognito…</> : <><Icon name="alert" />{message}</>}
        </p>}
        <section className="lf-hero" aria-labelledby="hero-title">
          <div className="lf-hero-copy">
            <h1 id="hero-title" className="lf-hero-title">Build a portfolio that brings your work to life.<span className="lf-caret" aria-hidden="true" /></h1>
            <p className="lf-hero-lede">LiveFolio is a portfolio studio for developers. Shape your story, deploy live projects from GitHub, and share it all with one link.</p>
            <div className="lf-hero-actions">
              <button className="lf-btn lf-btn--primary lf-btn--lg" disabled={busy}
                onClick={() => session ? navigate('/') : start('signup')}>{session ? 'Open my portfolio' : 'Create your portfolio'}</button>
              <a className="lf-link" href="#examples">See examples</a>
            </div>
          </div>
          <HeroStudio />
        </section>

        <section id="how-it-works" className="lf-steps" aria-labelledby="benefits-title">
          <div className="lf-section-head">
            <h2 id="benefits-title" className="lf-section-title">How it works</h2>
            <p>From first draft to a page where people can run what you built.</p>
          </div>
          <ol className="lf-step-list">
            {steps.map(({ title, detail, artifact }, index) => (
              <li key={title} className="lf-step">
                <span className="lf-step-index" aria-hidden="true">{index + 1}</span>
                <h3>{title}</h3>
                <p>{detail}</p>
                <p className="lf-step-artifact" aria-hidden="true">{artifact}</p>
              </li>
            ))}
          </ol>
        </section>

        <section id="examples" className="lf-examples" aria-labelledby="examples-title">
          <div className="lf-section-head">
            <h2 id="examples-title" className="lf-section-title">See what you can build.</h2>
            <p>Two portfolios, two ways to lead with the work.</p>
          </div>
          <div className="lf-example-grid">
            {examples.map((example) => <ExamplePortfolio key={example.id} example={example} />)}
          </div>
        </section>

        <section className="lf-closing" aria-labelledby="closing-title">
          <h2 id="closing-title" className="lf-closing-title">Your work, at your own address.</h2>
          <p className="lf-closing-address lf-code" aria-hidden="true"><span>your-name</span>.{domain}</p>
          <button className="lf-btn lf-btn--on-dark lf-btn--lg" disabled={busy}
            onClick={() => session ? navigate('/') : start('signup')}>{session ? 'Open my portfolio' : 'Create your portfolio'}</button>
        </section>
      </main>}

      {(landing || section || path === '/dashboard') && <footer className={landing ? 'lf-footer' : 'lf-footer lf-footer--app'}>
        <a className="lf-wordmark lf-wordmark--quiet" href={homeUrl} onClick={event => follow(event, homeUrl)}><BrandMark size={22} />LiveFolio</a>
        <div className="lf-footer-links">
          {landing && <a className="lf-footer-link" href="/admin" onClick={event => follow(event, '/admin')}>Admin sign-in</a>}
          {landing && <button className="lf-footer-link" disabled={busy} onClick={() => start('reset')}>Reset password</button>}
          <a className="lf-footer-link" href="#main">Back to top</a>
        </div>
      </footer>}
    </>
  );
}
