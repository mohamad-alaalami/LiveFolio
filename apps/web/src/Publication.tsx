import React, { useEffect, useId, useRef, useState } from 'react';
import { ProjectDeployment } from './ProjectDeployment';

const publicationPath = '/api/portfolio/publication';

export function publicPortfolioUrl(subdomain: string) {
  const suffix = import.meta.env.VITE_PORTFOLIO_DOMAIN;
  return suffix ? `https://${subdomain}.${suffix}/` : `/p/${subdomain}`;
}

type PublishedProject = { id: string; name: string };
type PublicationState = { published: boolean; subdomain: string; canRollback: boolean; liveProjects: PublishedProject[] };

export function PublicationControls({ token, pending, blocked, onProjectDeployed }: {
  token: string; pending: boolean; blocked?: string; onProjectDeployed?: (id: string) => void;
}) {
  const [state, setState] = useState<PublicationState>();
  const [buildRefresh, setBuildRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [busyAction, setBusyAction] = useState<'publish' | 'unpublish' | 'rollback' | null>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  function openDetails() {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }

  useEffect(() => {
    const controller = new AbortController();
    fetch(publicationPath, {
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
      cache: 'no-store',
    }).then(async response => {
      if (!response.ok) throw new Error();
      setState(await response.json());
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not check publication status.');
    });
    return () => controller.abort();
  }, [token, attempt]);

  async function change(action: 'publish' | 'unpublish' | 'rollback') {
    if (!state || busy || (action === 'publish' && (pending || blocked))) return;
    openDetails();
    setBusy(true);
    setBusyAction(action);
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
      if (!response.ok) throw new Error();
      setState(method === 'DELETE' ? { ...state, published: false, canRollback: false, liveProjects: [] } : await response.json());
      setBuildRefresh(value => value + 1);
      if (action === 'rollback') setNotice('Previous version is live.');
      if (action === 'publish') setNotice('Your portfolio is published. Live project builds may still be running.');
    } catch {
      setError('Could not update publication. Try again.');
    } finally {
      setBusy(false);
      setBusyAction(null);
    }
  }

  const publicUrl = state && publicPortfolioUrl(state.subdomain);
  const publicLink = publicUrl && (typeof window === 'undefined' ? publicUrl : new URL(publicUrl, window.location.origin).href);
  return <>
  <div className="record-actions">
    {state ? <>
      <button type="button" className="button button-primary" disabled={busy || pending || Boolean(blocked)}
        onClick={() => change('publish')}>{state.published ? 'Publish changes' : 'Publish'}</button>
      <button type="button" className="button button-outline" onClick={openDetails}>Open details</button>
      <p role="status">{busy ? 'Updating publication…' : blocked || (pending ? 'Saving changes' :
        notice || (state.published ? 'Published' : 'Unpublished'))}</p>
    </> : error ? <button type="button" onClick={() => {
      setError('');
      setAttempt(value => value + 1);
    }}>Retry publication status</button> : <p role="status">Checking publication…</p>}
  </div>
  <dialog ref={dialog} className="lf-publication-dialog" aria-labelledby={titleId}
    onCancel={event => { if (busy) event.preventDefault(); }}>
    <div className="lf-publication-card">
      <header className="lf-publication-card-head">
        <div>
          <p className="lf-publication-eyebrow">Portfolio publication</p>
          <h2 id={titleId}>{busyAction === 'publish' ? 'Publishing portfolio…'
            : busyAction === 'rollback' ? 'Restoring previous version…'
              : busyAction === 'unpublish' ? 'Unpublishing portfolio…'
                : state?.published ? 'Your portfolio is published' : 'Publication details'}</h2>
        </div>
        <button type="button" className="button button-outline" disabled={busy}
          onClick={() => dialog.current?.close()}>Close</button>
      </header>
      <p role="status" className="lf-publication-summary">{busy ? 'Please wait while your publication is updated.'
        : error || notice || (state?.published ? 'Your portfolio is available at this link.' : 'Your portfolio is not published yet.')}</p>
      {state?.published && publicLink && <div className="lf-publication-link">
        <span>Public portfolio link</span>
        <a href={publicUrl} target="_blank" rel="noreferrer">{publicLink}</a>
      </div>}
      {state?.published && state.liveProjects?.length > 0 && <section className="lf-publication-builds" aria-label="Live project builds">
        <h3>Live project builds</h3>
        <p>Project images build after publishing. Ready projects start when someone opens your portfolio, according to the admin setting.</p>
        <ul>{state.liveProjects.map(project => <li key={project.id}>
          <h4>{project.name}</h4>
          <ProjectDeployment key={`${project.id}-${buildRefresh}`} id={project.id} token={token}
            statusOnly onDeployed={() => onProjectDeployed?.(project.id)} />
        </li>)}</ul>
      </section>}
      {state?.published && <div className="lf-publication-card-actions">
        {state.canRollback && <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('rollback')}>Rollback</button>}
        <button type="button" className="button button-outline" disabled={busy}
          onClick={() => change('unpublish')}>Unpublish</button>
      </div>}
    </div>
  </dialog>
  </>;
}
