import React, { useEffect, useRef, useState } from 'react';
import { Icon } from './ui/Icon';

type Status = { connected: boolean; login: string | null };

export function useGithubToken(accessToken?: string) {
  const [status, setStatus] = useState<Status | undefined>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!accessToken) return;
    const controller = new AbortController();
    fetch('/api/portfolio/github-token', {
      headers: { Authorization: `Bearer ${accessToken}` }, cache: 'no-store', signal: controller.signal,
    }).then(async response => {
      if (response.ok && !controller.signal.aborted) setStatus(await response.json());
    }).catch(() => undefined);
    return () => controller.abort();
  }, [accessToken, attempt]);
  return { status, refresh: () => setAttempt(n => n + 1), setStatus };
}

// A small modal for connecting a fine-grained PAT. One token covers all the owner's
// private repos; the button appears on every live project but opens the same dialog.
export function GithubConnectButton({ status, accessToken, onChange }: {
  status: Status | undefined; accessToken?: string; onChange: (status: Status) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function open() {
    setError(''); setToken('');
    dialog.current?.showModal();
  }
  function close() { dialog.current?.close(); }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!token.trim() || !accessToken) return;
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/portfolio/github-token', {
        method: 'PUT',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: token.trim() }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(body?.error?.message
          || (response.status === 503 ? 'GitHub connection is not available on this server.'
            : response.status === 502 ? 'GitHub did not answer. Try again.' : 'Could not save the token.'));
        return;
      }
      onChange(body);
      setToken('');
      close();
    } finally { setBusy(false); }
  }

  async function disconnect() {
    if (!accessToken || !confirm('Disconnect GitHub? Private-repo builds will stop working until you reconnect.')) return;
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/portfolio/github-token', {
        method: 'DELETE', headers: { Authorization: `Bearer ${accessToken}` },
      });
      if (!response.ok) { setError('Could not disconnect. Try again.'); return; }
      onChange({ connected: false, login: null });
      close();
    } finally { setBusy(false); }
  }

  const connected = status?.connected;
  return <>
    <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={open}
      aria-label={connected ? `GitHub connected as @${status?.login}. Open settings.` : 'Connect GitHub for private repo builds'}>
      <Icon name="github" size={14} />
      {connected ? <>Connected as <span translate="no">@{status?.login}</span></> : 'Connect GitHub'}
    </button>
    <dialog ref={dialog} className="lf-github-dialog" aria-label="Connect GitHub">
      <form onSubmit={save}>
        <header><h3>Connect GitHub for private repos</h3><button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" onClick={close}>Close</button></header>
        <p>Paste a fine-grained Personal Access Token with <strong>Contents: Read-only</strong> for the repositories you want to build live. One token covers all your private repos. Public repos never need this.</p>
        <p><a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener noreferrer">Create a fine-grained token on GitHub ↗</a></p>
        <label className="lf-field">
          <span className="lf-label">GitHub token</span>
          <input className="lf-input lf-code" type="password" autoComplete="off" spellCheck={false}
            placeholder="github_pat_…" value={token} onChange={event => setToken(event.target.value)}
            minLength={20} maxLength={400} required />
          <small className="lf-hint">We store it in AWS Secrets Manager and only use it for the repos you build live. You can revoke it any time from GitHub.</small>
        </label>
        {error && <p className="lf-error" role="alert"><Icon name="alert" />{error}</p>}
        {connected && <p className="lf-hint">Currently connected as <strong translate="no">@{status?.login}</strong>.</p>}
        <footer>
          {connected && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm" disabled={busy} onClick={disconnect}>Disconnect</button>}
          <button type="submit" className="lf-btn lf-btn--primary lf-btn--sm" disabled={busy || !token.trim()}>
            {connected ? 'Replace token' : 'Connect'}
          </button>
        </footer>
      </form>
    </dialog>
  </>;
}
