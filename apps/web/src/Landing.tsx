import React, { useEffect, useRef, useState } from 'react';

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
  const [entry, setEntry] = useState<'login' | 'signup' | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const panel = dialog.current;
    if (entry && panel && !panel.open) panel.showModal();
  }, [entry]);

  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="site-header">
        <a className="wordmark" href="./" aria-label="LiveFolio home">
          <span className="brand-mark" aria-hidden="true">▱</span>
          LiveFolio
        </a>
        <nav className="site-nav" aria-label="Main navigation">
          <a href="#how-it-works">How it works</a>
          <a href="#examples">Examples</a>
        </nav>
        <div className="header-actions">
          <button className="button button-outline" onClick={() => setEntry('login')}>Log in</button>
          <button className="button button-primary" onClick={() => setEntry('signup')}>Start now</button>
        </div>
      </header>

      <main id="main">
        <section className="hero shell" aria-labelledby="hero-title">
          <div className="hero-copy">
            <h1 id="hero-title">Build a portfolio that brings your work to life.</h1>
            <p>Show what you’ve built, let visitors try your projects, and share it all with one link.</p>
            <div className="hero-actions">
              <button className="button button-primary" onClick={() => setEntry('signup')}>Create your portfolio <span aria-hidden="true">↗</span></button>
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
      </main>

      <footer className="site-footer">
        <a className="wordmark" href="./">LiveFolio</a>
        <a className="text-link" href="#main">Back to top ↑</a>
      </footer>

      <dialog ref={dialog} className="account-dialog" aria-labelledby="account-title" onClose={() => setEntry(null)}>
        <h2 id="account-title">{entry === 'login' ? 'Log in to LiveFolio' : 'Create your LiveFolio account'}</h2>
        <p>Account access is coming soon. You can explore the portfolio examples in the meantime.</p>
        <form method="dialog"><button className="button button-primary">Back to LiveFolio</button></form>
      </dialog>
    </>
  );
}
