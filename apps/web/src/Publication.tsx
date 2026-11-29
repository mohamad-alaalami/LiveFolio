import React, { useEffect, useRef, useState } from 'react';
import { progressText } from './publishedData.js';
import { AiVideoPublishOffer } from './AiDemoVideo';

const publicationPath = '/api/portfolio/publication';

export function publicPortfolioUrl(subdomain: string) {
  const suffix = import.meta.env.VITE_PORTFOLIO_DOMAIN;
  const site = (import.meta.env.VITE_PORTFOLIO_SITE || '').replace(/\/+$/, '');
  return suffix ? `https://${subdomain}.${suffix}/` : site ? `${site}/${subdomain}` : `/p/${subdomain}`;
}

// A live project's own page inside the portfolio (projectRoutes.ts).
export function publicProjectUrl(subdomain: string, slug?: string | null) {
  const base = publicPortfolioUrl(subdomain);
  return slug ? base.replace(/\/?$/, '/') + encodeURIComponent(slug) : base;
}

type ProjectProgress = { name: string; state: string; reused: boolean; failure?: string | null };
type Job = {
  id: string;
  state: 'PENDING' | 'BUILDING' | 'PUBLISHING' | 'SUCCEEDED' | 'FAILED' | 'SUPERSEDED';
  failure?: string | null;
  projects: ProjectProgress[];
};
type Status = { published: boolean; subdomain: string; canRollback: boolean; publishing: boolean; job: Job | null };

export function PublicationControls({ token, pending, blocked }: { token: string; pending: boolean; blocked?: string }) {
  const [state, setState] = useState<Status>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const publishing = Boolean(state?.publishing);
  // Lumi's video offer appears only when a publish finishes while the editor is open.
  const sawPublishing = useRef(false);
  const [justPublished, setJustPublished] = useState('');

  function openDetails() { if (dialog.current && !dialog.current.open) dialog.current.showModal(); }

  useEffect(() => {
    // Check once, then again every 2 seconds while a publish is running.
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      fetch(publicationPath, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
        cache: 'no-store',
      }).then(async response => {
        if (!response.ok) throw new Error();
        const next: Status = await response.json();
        if (controller.signal.aborted) return;
        setState(next);
        if (next.publishing) { sawPublishing.current = true; setAttempt(value => value + 1); } // check again in 2 seconds
        else if (next.job?.state === 'SUCCEEDED') {
          setNotice(current => current || 'Published.');
          if (sawPublishing.current) { sawPublishing.current = false; setJustPublished(next.job.id); }
        }
      }).catch(() => {
        if (!controller.signal.aborted) setError('Could not check publication status.');
      });
    }, state && publishing ? 2000 : 0);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [token, attempt, publishing]);

  async function change(action: 'publish' | 'unpublish' | 'rollback') {
    if (!state || busy || publishing || (action === 'publish' && (pending || blocked))) return;
    if (action === 'publish') openDetails();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const path = action === 'rollback' ? publicationPath + '/rollback' : publicationPath;
      const method = action === 'unpublish' ? 'DELETE' : 'POST';
      const response = await fetch(path, { method, headers: { Authorization: `Bearer ${token}` } });
      if (action === 'rollback' && response.status === 409) {
        setError('There is no other published version to restore.');
        setAttempt(value => value + 1);
        return;
      }
      if (response.status === 401 || response.status === 403) {
        setError(response.status === 401 ? 'Your session has expired. Sign in again.'
          : 'Publication changes are unavailable while an admin has disabled this portfolio.');
        return;
      }
      if (response.status === 422) {
        const body = await response.json().catch(() => undefined);
        const problems: string[] = body?.detail?.problems ?? [];
        setError(['Fix these before publishing:', ...problems].join(' '));
        return;
      }
      if (!response.ok) throw new Error();
      if (action === 'unpublish') setState({ ...state, published: false, canRollback: false, publishing: false });
      else setState(await response.json());
      if (action === 'rollback') setNotice('Previous version restored. The public page updates within a minute.');
      if (action === 'unpublish') setNotice('Unpublished. The public page goes offline within a minute.');
    } catch {
      setError('Could not update publication. Try again.');
    } finally {
      setBusy(false);
    }
  }

  const failed = state?.job?.state === 'FAILED' && !publishing;
  const publicUrl = state && publicPortfolioUrl(state.subdomain);
  return <div className="record-actions">
    {state ? <>
      <button type="button" className="button button-primary" disabled={busy || publishing || pending || Boolean(blocked)}
        onClick={() => change('publish')}>{publishing ? 'Publishing…' : state.published ? 'Publish changes' : 'Publish'}</button>
      <button type="button" className="button button-outline" onClick={openDetails}>Open details</button>
      {state.published && <>
        {state.canRollback && <button type="button" className="button button-outline" disabled={busy || publishing}
          onClick={() => change('rollback')}>Rollback</button>}
        <button type="button" className="button button-outline" disabled={busy || publishing}
          onClick={() => change('unpublish')}>Unpublish</button>
      </>}
      <p role="status">{busy ? 'Updating publication…' : publishing && state.job ? progressText(state.job)
        : blocked || (pending ? 'Save draft changes before publishing.' :
          notice || (state.published ? 'Published' : 'Unpublished'))}</p>
      {failed && <p role="alert">{state.job?.failure || 'Publishing failed.'}{' '}
        {state.published ? 'Your previous version is still live.' : 'Nothing has been published.'}</p>}
    </> : error ? <button type="button" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry publication status</button> : <p role="status">Checking publication…</p>}
    {error && <p role="alert">{error}</p>}
    {state?.job?.state === 'SUCCEEDED' && !publishing && justPublished === state.job.id
      && <AiVideoPublishOffer token={token} publicationId={state.job.id} />}
    <dialog ref={dialog} className="lf-publication-dialog" aria-label="Portfolio publication details">
      <div className="lf-publication-card">
        <header className="lf-publication-card-head"><div>
          <p className="lf-publication-eyebrow">Portfolio publication</p>
          <h2>{publishing ? 'Publishing your portfolio' : state?.published ? 'Your portfolio is published' : 'Publication details'}</h2>
        </div><button type="button" className="lf-btn lf-btn--secondary" onClick={() => dialog.current?.close()}>Close</button></header>
        <p className="lf-publication-summary" role="status">{busy ? 'Submitting publication…'
          : publishing && state?.job ? progressText(state.job)
            : failed ? state?.job?.failure || 'Publishing failed.'
              : state?.published ? 'Your portfolio is available at this link.' : 'Your portfolio is not published yet.'}</p>
        {state?.published && publicUrl && <div className="lf-publication-link"><span>Public portfolio link</span>
          <a href={publicUrl} target="_blank" rel="noopener noreferrer">{publicUrl}</a>
          <a className="lf-btn lf-btn--secondary" href={publicUrl} target="_blank" rel="noopener noreferrer">Open public portfolio</a></div>}
        {!!state?.job?.projects.length && <section className="lf-publication-builds"><h3>Live project builds</h3>
          <ul>{state.job.projects.map(project => <li key={project.name}><h4>{project.name}</h4>
            <p>{project.state}{project.failure ? `: ${project.failure}` : ''}</p></li>)}</ul></section>}
      </div>
    </dialog>
  </div>;
}
