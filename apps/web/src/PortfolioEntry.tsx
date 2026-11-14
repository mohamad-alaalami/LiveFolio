import React, { useEffect, useState } from 'react';

type Portfolio = { id: string; subdomain: string };

export function PortfolioEntry({ accessToken }: { accessToken: string }) {
  const [portfolio, setPortfolio] = useState<Portfolio | null | undefined>();
  const [attempt, setAttempt] = useState(0);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);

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
        body: JSON.stringify({ subdomain }),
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

  return (
    <main id="main" className="shell portfolio-entry">
      {portfolio ? (
        <section data-portfolio-id={portfolio.id}>
          <h1>Edit your portfolio</h1>
          <p>Portfolio name: <strong>{portfolio.subdomain}</strong></p>
          <p>Your portfolio is ready for the editor.</p>
        </section>
      ) : portfolio === null ? (
        <section>
          <h1>Create your portfolio</h1>
          <form onSubmit={create}>
            <label htmlFor="subdomain">Portfolio address name</label>
            <input id="subdomain" name="subdomain" pattern={"[a-z0-9]([a-z0-9\\-]{0,61}[a-z0-9])?"} maxLength={63} required aria-describedby="subdomain-hint" />
            <p id="subdomain-hint">Use lowercase letters, numbers, and hyphens. Start and end with a letter or number.</p>
            <button className="button button-primary" disabled={saving}>{saving ? 'Creating…' : 'Create portfolio'}</button>
          </form>
        </section>
      ) : message ? (
        <button className="button button-outline" onClick={() => { setMessage(''); setAttempt(attempt + 1); }}>Try again</button>
      ) : (
        <p role="status">Loading your portfolio…</p>
      )}
      {message && <p role="alert">{message}</p>}
    </main>
  );
}
