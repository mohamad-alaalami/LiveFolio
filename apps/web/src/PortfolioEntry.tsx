import React, { useEffect, useState } from 'react';
import { PortfolioBuilder, TemplateSection } from './PortfolioBuilder';
import { PortfolioTemplate } from './PortfolioTemplate';
import { templateSample } from './templateSample';
import { publicPortfolioUrl } from './Publication';
import { Icon } from './ui/Icon';
import type { TemplateId } from './templates';

const subdomainPattern = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/;

type Portfolio = { id: string; subdomain: string };

export function PortfolioEntry({ accessToken }: { accessToken: string }) {
  const [portfolio, setPortfolio] = useState<Portfolio | null | undefined>();
  const [attempt, setAttempt] = useState(0);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState('');
  const [template, setTemplate] = useState<TemplateId>('index');
  const [showExample, setShowExample] = useState(false);

  useEffect(() => {
    const request = new AbortController();
    fetch('/api/portfolio', {
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: 'no-store',
      signal: request.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error('Portfolio lookup failed');
      setPortfolio(await response.json());
    }).catch(() => {
      if (!request.signal.aborted) setMessage('Could not load your portfolio. Try again.');
    });
    return () => request.abort();
  }, [accessToken, attempt]);

  async function create(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const subdomain = new FormData(event.currentTarget).get('subdomain');
    setSaving(true);
    setMessage('');
    try {
      const response = await fetch('/api/portfolio', {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ subdomain, template }),
      });
      if (response.status === 409) {
        setMessage('That portfolio address is unavailable. Choose another name.');
        return;
      }
      if (!response.ok) throw new Error('Portfolio creation failed');
      setPortfolio(await response.json());
    } catch {
      setMessage('Could not create your portfolio. Try again.');
    } finally {
      setSaving(false);
    }
  }

  const domain = import.meta.env.VITE_PORTFOLIO_DOMAIN;
  const valid = subdomainPattern.test(name);

  return (
    <main id="main" className={portfolio ? 'lf-surface lf-entry lf-entry--studio' : 'lf-surface lf-entry'}>
      {portfolio ? (
        <PortfolioBuilder key={portfolio.id} subdomain={portfolio.subdomain} accessToken={accessToken} />
      ) : portfolio === null ? (
        <section className="lf-claim" aria-labelledby="claim-title">
          <div className="lf-claim-copy">
            <h1 id="claim-title" className="lf-claim-title">Create your portfolio</h1>
            <p>Choose a layout, see how it looks, then pick the address people will use to find your work.</p>
            <div className="lf-claim-preview-controls">
              <h2>Preview</h2>
              <a className="lf-btn lf-btn--ghost lf-btn--sm" href="#subdomain">Skip preview</a>
              <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm"
                aria-pressed={showExample} onClick={() => setShowExample(current => !current)}>
                {showExample ? 'Show blank page' : 'Show filled example'}
              </button>
            </div>
            <div className="lf-claim-template-preview" aria-label={`${template} template preview${showExample ? ' with example content' : ', blank'}`}>
              {showExample && <PortfolioTemplate content={{ ...templateSample, template }} />}
            </div>
          </div>
          <form className="lf-claim-form" onSubmit={create}>
            <h2 className="lf-claim-template-heading">Choose your layout</h2>
            <TemplateSection selected={template} onSelect={setTemplate} />
            <h2 className="lf-claim-address-heading">Choose your address</h2>
            <label className="lf-label" htmlFor="subdomain">Portfolio address name</label>
            <div className="lf-address-field" data-valid={valid}>
              {!domain && !import.meta.env.VITE_PORTFOLIO_SITE && <span className="lf-address-affix" aria-hidden="true">/p/</span>}
              <input id="subdomain" name="subdomain" className="lf-address-input" pattern={"[a-z0-9]([a-z0-9\\-]{0,61}[a-z0-9])?"}
                maxLength={63} required aria-describedby="subdomain-hint" autoComplete="off" autoCapitalize="none"
                spellCheck={false} placeholder="your-name" value={name} onChange={event => setName(event.target.value)} />
              {domain && <span className="lf-address-affix" aria-hidden="true">.{domain}</span>}
            </div>
            <p id="subdomain-hint" className="lf-hint">Use lowercase letters, numbers, and hyphens. Start and end with a letter or number.</p>
            <p className="lf-claim-preview" aria-live="polite">
              {valid ? <><Icon name="check" />Your portfolio will be at <span className="lf-code">{publicPortfolioUrl(name).replace(/^https?:\/\//, '').replace(/\/$/, '')}</span></>
                : name ? <><Icon name="edit" />That name can’t be used as an address yet. Check the rules above.</>
                  : null}
            </p>
            <button className="lf-btn lf-btn--primary lf-btn--lg" disabled={saving} aria-busy={saving}>{saving ? 'Creating…' : 'Create portfolio'}</button>
            {message && <p role="alert" className="lf-error"><Icon name="alert" />{message}</p>}
          </form>
        </section>
      ) : message ? (
        <section className="lf-entry-state">
          <div className="lf-callout" data-tone="danger">
            <Icon name="alert" />
            <div className="lf-callout-body">
              <p role="alert">{message}</p>
              <button className="lf-btn lf-btn--secondary lf-btn--sm" onClick={() => { setMessage(''); setAttempt(attempt + 1); }}>Try again</button>
            </div>
          </div>
        </section>
      ) : (
        <section className="lf-entry-state lf-entry-loading">
          <div className="lf-entry-skeleton" aria-hidden="true">
            <span className="lf-skeleton" />
            <span className="lf-skeleton" />
            <span className="lf-skeleton" />
          </div>
          <p role="status" className="lf-sync-line"><span className="lf-signal-dot" data-active="true" />Loading your portfolio…</p>
        </section>
      )}
      {message && portfolio && <p role="alert" className="lf-error">{message}</p>}
    </main>
  );
}
