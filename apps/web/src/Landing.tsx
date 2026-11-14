import React, { useState } from 'react';
import { AdminDashboard } from './AdminDashboard';
import { PortfolioEntry } from './PortfolioEntry';
import { useAccount } from './useAccount';

const examples = [
  {
    id: 'maya',
    name: 'Maya Chen',
    initials: 'MC',
    role: 'Full-stack developer',
    summary: 'I build tools that make complex work feel simple.',
    project: 'Orbit',
    detail: 'A shared workspace for planning and tracking product releases.',
    stack: 'React · FastAPI · PostgreSQL',
    theme: 'lavender',
  },
  {
    id: 'alex',
    name: 'Alex Rivera',
    initials: 'AR',
    role: 'Creative developer',
    summary: 'I build simple interfaces for exploring data.',
    project: 'Fieldnote',
    detail: 'A visual notebook for collecting and mapping field observations.',
    stack: 'TypeScript · Python · MapLibre',
    theme: 'mint',
  },
] as const;

const benefits = [
  { icon: '▤', title: 'Build your portfolio', detail: 'Bring your experience, skills, and projects together in a clean layout.' },
  { icon: '▷', title: 'Show projects in action', detail: 'Give visitors a way to try supported projects right from your portfolio.' },
  { icon: '↗', title: 'Share one link', detail: 'Publish a standalone page you can share with recruiters and collaborators.' },
];

function PortfolioPreview({ example }: { example: typeof examples[number] }) {
  return (
    <div className={`portfolio-window ${example.theme}`}>
      <div className="window-chrome">
        <span className="window-dots" aria-hidden="true"><i /><i /><i /></span>
        <span>Portfolio example</span>
      </div>
      <div className="portfolio-content">
        <div className="profile">
          <span className="avatar" aria-hidden="true">{example.initials}</span>
          <div><strong>{example.name}</strong><span>{example.role}</span></div>
        </div>
        <p>{example.summary}</p>
        <div className="sample-project">
          <div className="project-art" aria-hidden="true">
            <span className="art-orbit art-orbit-first" />
            <span className="art-orbit art-orbit-second" />
            <span className="art-core" />
          </div>
          <div className="project-copy">
            <strong>{example.project}</strong>
            <p>{example.detail}</p>
            <small>{example.stack}</small>
          </div>
        </div>
      </div>
    </div>
  );
}

export function App() {
  const { session, message, busy, start, logout } = useAccount();
  const [showPortfolio, setShowPortfolio] = useState(false);
  const showAdmin = session?.role === 'admin' && !showPortfolio;

  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="site-header">
        <a className="wordmark" href="./" aria-label="LiveFolio home">
          <span className="brand-mark" aria-hidden="true">▱</span>
          LiveFolio
        </a>
        {!session && <nav className="site-nav" aria-label="Main navigation">
          <a href="#how-it-works">How it works</a>
          <a href="#examples">Examples</a>
        </nav>}
        <div className="header-actions">
          {session ? (
            <>
              {session.role === 'admin' && <button className="button button-outline" type="button"
                onClick={() => setShowPortfolio(value => !value)}>{showAdmin ? 'My portfolio' : 'Admin dashboard'}</button>}
              <span>{session.role === 'admin' ? 'Admin' : 'Developer'}</span>
              <button className="button button-outline" onClick={() => { setShowPortfolio(false); logout(); }}>Log out</button>
            </>
          ) : (
            <>
              <button className="button button-outline" disabled={busy} onClick={() => start('login')}>Log in</button>
              <button className="button button-primary" disabled={busy} onClick={() => start('signup')}>Start now</button>
            </>
          )}
        </div>
      </header>

      {showAdmin && session ? <AdminDashboard key={session.subject} token={session.accessToken} /> : session ? <PortfolioEntry key={session.subject} accessToken={session.accessToken} /> : <main id="main">
        {(message || busy) && <p className="account-status shell" role="status">{busy ? 'Connecting to Cognito…' : message}</p>}
        <section className="hero shell" aria-labelledby="hero-title">
          <div className="hero-copy">
            <h1 id="hero-title">Build a portfolio that brings your work to life.</h1>
            <p>Show what you’ve built, let visitors try your projects, and share it all with one link.</p>
            <div className="hero-actions">
              {!session && <button className="button button-primary" disabled={busy} onClick={() => start('signup')}>Create your portfolio <span aria-hidden="true">↗</span></button>}
              <a className="text-link" href="#examples">See examples <span aria-hidden="true">↓</span></a>
            </div>
          </div>
          <PortfolioPreview example={examples[0]} />
        </section>

        <section id="how-it-works" className="benefits shell" aria-labelledby="benefits-title">
          <h2 id="benefits-title" className="visually-hidden">How it works</h2>
          {benefits.map(({ icon, title, detail }) => (
            <article key={title}>
              <span className="benefit-icon" aria-hidden="true">{icon}</span>
              <h3>{title}</h3>
              <p>{detail}</p>
            </article>
          ))}
        </section>

        <section id="examples" className="examples" aria-labelledby="examples-title">
          <div className="shell">
            <h2 id="examples-title">See what you can build.</h2>
            <div className="example-grid">
              {examples.map((example) => <PortfolioPreview key={example.id} example={example} />)}
            </div>
          </div>
        </section>
      </main>}

      <footer className="site-footer">
        <a className="wordmark" href="./">LiveFolio</a>
        {!session && <button className="text-link reset-link" disabled={busy} onClick={() => start('login')}>Admin sign-in</button>}
        {!session && <button className="text-link reset-link" disabled={busy} onClick={() => start('reset')}>Reset password</button>}
        <a className="text-link" href="#main">Back to top ↑</a>
      </footer>

    </>
  );
}
