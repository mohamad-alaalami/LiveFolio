import React, { useEffect, useRef, useState } from 'react';

type Session = {
  visitorSessionId: string;
  heartbeatIntervalSeconds: number;
  startupTimeoutSeconds: number;
};
type RuntimeStatus = { state: string; url?: string };
type Project = { id: string; name?: string };

async function request<T>(path: string, method: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method, cache: 'no-store', signal: AbortSignal.timeout(15000),
    ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  });
  if (!response.ok) throw Object.assign(new Error('Preview request failed'), { status: response.status });
  return response.status === 204 ? undefined as T : response.json();
}

export function usePublicPreview(label: string, enabled: boolean) {
  const base = '/api/public/portfolios/' + encodeURIComponent(label) + '/preview';
  const visitId = useRef<string>(undefined);
  const pending = useRef<Promise<Session | null>>(undefined);
  const release = useRef<Promise<void>>(undefined);
  const [project, setProject] = useState<Project>();

  function visit(refresh = false) {
    if (pending.current && !refresh) return pending.current;
    visitId.current ??= crypto.randomUUID();
    pending.current = request<Session | null>(base + '/visit', 'POST', { requestId: visitId.current })
      .catch(() => null);
    return pending.current;
  }

  useEffect(() => {
    if (!enabled) return;
    function prewarm() {
      if (document.visibilityState === 'visible') {
        document.removeEventListener('visibilitychange', prewarm);
        void visit();
      }
    }
    document.addEventListener('visibilitychange', prewarm);
    prewarm();
    return () => document.removeEventListener('visibilitychange', prewarm);
  }, [enabled, base]);

  async function launch(projectId: string) {
    await release.current;
    const projectPath = base + '/projects/' + encodeURIComponent(projectId);
    const requestId = crypto.randomUUID();
    let session = await (pending.current ?? visit());
    if (!session) session = await visit(true);
    if (!session) return { status: { state: 'UNAVAILABLE' }, session };
    const start = (active: Session) => request<RuntimeStatus>(projectPath + '/launch', 'POST', {
      requestId, visitorSessionId: active.visitorSessionId,
    });

    const result = await start(session).catch(async error => {
      // A visitor may leave the tab idle longer than the configured session lifetime.
      if (error.status !== 404 && error.status !== 403) throw error;
      session = await visit(true);
      if (!session) return { state: 'UNAVAILABLE' };
      return start(session);
    });
    return { session, status: result };
  }

  function heartbeat(session: Session, projectId: string | null) {
    return request<void>(base + '/heartbeat', 'PUT', {
      visitorSessionId: session.visitorSessionId, activeProjectId: projectId,
    });
  }

  function close(session: Session | null) {
    if (session) release.current = heartbeat(session, null).catch(() => undefined);
    setProject(undefined);
  }

  return {
    open: setProject,
    dialog: project && <PublicProjectPreview
      key={project.id} project={project} launch={() => launch(project.id)} onClose={close}
      heartbeat={session => heartbeat(session, project.id)}
      check={() => request<RuntimeStatus>(base + '/projects/' + encodeURIComponent(project.id) + '/status', 'GET')}
    />,
  };
}

function PublicProjectPreview({ project, launch, onClose, heartbeat, check }: {
  project: Project;
  launch: () => Promise<{ status: RuntimeStatus; session: Session | null }>;
  onClose: (session: Session | null) => void;
  heartbeat: (session: Session) => Promise<void>;
  check: () => Promise<RuntimeStatus>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const operation = useRef({ launch, heartbeat, check });
  const [state, setState] = useState<RuntimeStatus>({ state: 'STARTING' });
  const [attempt, setAttempt] = useState(0);
  const [submitting, setSubmitting] = useState(true);
  const [collapsed, setCollapsed] = useState(false);
  const [session, setSession] = useState<Session | null>(null);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  useEffect(() => {
    let current = true;
    let poll: ReturnType<typeof setTimeout>;
    let renew: ReturnType<typeof setTimeout>;
    const actions = operation.current;

    async function update(active: Session, result: RuntimeStatus, deadline: number) {
      if (!current) return;
      if (result.state === 'STARTING' || result.state === 'HEALTH_CHECKING') {
        if (Date.now() >= deadline) {
          setState({ state: 'TIMEOUT' });
          clearTimeout(renew);
          return;
        }
        poll = setTimeout(() => {
          actions.check().then(next => update(active, next, deadline)).catch(failed);
        }, 2000);
      } else if (result.state !== 'READY') {
        clearTimeout(renew);
      }
      setState(result);
    }

    function failed() {
      if (!current) return;
      clearTimeout(poll);
      clearTimeout(renew);
      setState({ state: 'UNAVAILABLE' });
    }

    async function keepAlive(active: Session) {
      await actions.heartbeat(active);
      if (current) scheduleHeartbeat(active);
    }

    function scheduleHeartbeat(active: Session) {
      renew = setTimeout(() => { void keepAlive(active).catch(failed); }, active.heartbeatIntervalSeconds * 1000);
    }

    actions.launch().then(({ session: active, status }) => {
      if (!current) return;
      setSession(active);
      if (active) {
        scheduleHeartbeat(active);
        void update(active, status, Date.now() + active.startupTimeoutSeconds * 1000);
      } else {
        setState(status);
      }
    }).catch(failed).finally(() => {
      if (current) setSubmitting(false);
    });

    return () => {
      current = false;
      clearTimeout(poll);
      clearTimeout(renew);
    };
  }, [attempt]);

  const starting = state.state === 'STARTING' || state.state === 'HEALTH_CHECKING';
  const ready = state.state === 'READY' && state.url;
  const message = ready ? 'Ready' : starting ? 'Starting…' : ({
    DOMAIN_PENDING: 'This project’s preview address is still being set up.',
    TIMEOUT: 'The project took too long to start.',
    STOPPED: 'The preview has stopped.',
  }[state.state] ?? 'Could not launch this project.');

  return <dialog ref={dialog} className="public-project-dialog" aria-label={project.name || 'Project preview'}
    onCancel={event => { event.preventDefault(); if (!submitting) onClose(session); }}>
    <header className="public-project-header">
      <button type="button" className="button button-outline" disabled={submitting} onClick={() => onClose(session)}>
        Back to portfolio
      </button>
      {!collapsed && <><strong>{project.name}</strong><span className="preview-brand">LiveFolio</span></>}
      <span role={ready || starting ? 'status' : 'alert'}>{message}</span>
      <button type="button" className="button button-outline" aria-expanded={!collapsed}
        onClick={() => setCollapsed(value => !value)}>{collapsed ? 'Show header' : 'Collapse header'}</button>
    </header>
    {ready ? <iframe title={project.name || 'Project preview'} src={state.url}
      sandbox="allow-scripts allow-forms allow-same-origin" referrerPolicy="no-referrer" />
      : !starting && <button type="button" className="button button-primary preview-retry" onClick={() => {
        setSubmitting(true);
        setState({ state: 'STARTING' });
        setAttempt(value => value + 1);
      }}>Try launch again</button>}
  </dialog>;
}
