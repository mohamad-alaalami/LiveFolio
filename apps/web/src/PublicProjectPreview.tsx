import React, { useEffect, useId, useRef, useState, type RefObject } from 'react';

type Session = {
  visitorSessionId: string;
  heartbeatIntervalSeconds: number;
  startupTimeoutSeconds: number;
  activationMode: 'PREWARM_ALL' | 'PREWARM_FIRST_N' | 'MANUAL' | 'DISABLED';
  prewarmProjectCount: number;
  maxRunningContainersPerPortfolio: number;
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

export function usePublicPreview(label: string, portfolioName: string, enabled: boolean, inline = false) {
  const base = '/api/public/portfolios/' + encodeURIComponent(label) + '/preview';
  const visitId = useRef<string>(undefined);
  const pending = useRef<Promise<Session | null>>(undefined);
  const release = useRef<Promise<void>>(undefined);
  const activeHeartbeat = useRef<Promise<void>>(undefined);
  const launchRequest = useRef<Promise<{ status: RuntimeStatus; session: Session | null }>>(undefined);
  const [project, setProject] = useState<Project>();
  const [session, setSession] = useState<Session>();

  function visit(refresh = false) {
    if (pending.current && !refresh) return pending.current;
    visitId.current ??= crypto.randomUUID();
    pending.current = request<Session | null>(base + '/visit', 'POST', { requestId: visitId.current })
      .then(value => { if (value) setSession(value); return value; })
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

  function close() {
    release.current = launchRequest.current?.then(async result => {
      await activeHeartbeat.current?.catch(() => undefined);
      if (result.session) await heartbeat(result.session, null);
    }).catch(() => undefined);
    setProject(undefined);
  }

  return {
    open: setProject,
    session,
    retryVisit: () => visit(true),
    dialog: project && <PublicProjectPreview
      key={project.id} project={project} portfolioName={portfolioName} onClose={close} inline={inline}
      launch={() => {
        launchRequest.current = launch(project.id);
        return launchRequest.current;
      }}
      heartbeat={session => {
        activeHeartbeat.current = heartbeat(session, project.id);
        return activeHeartbeat.current;
      }}
      check={() => request<RuntimeStatus>(base + '/projects/' + encodeURIComponent(project.id) + '/status', 'GET')}
    />,
  };
}

function PublicProjectPreview({ project, portfolioName, launch, onClose, heartbeat, check, inline }: {
  project: Project;
  portfolioName: string;
  launch: () => Promise<{ status: RuntimeStatus; session: Session | null }>;
  onClose: () => void;
  heartbeat: (session: Session) => Promise<void>;
  check: () => Promise<RuntimeStatus>;
  inline: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const operation = useRef({ launch, heartbeat, check });
  const [state, setState] = useState<RuntimeStatus>({ state: 'STARTING' });
  const [attempt, setAttempt] = useState(0);
  const [submitting, setSubmitting] = useState(true);
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    if (!inline) element?.showModal();
    return () => { if (!inline) element?.close(); };
  }, [inline]);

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
      try {
        await actions.heartbeat(active);
      } catch (error) {
        // A stopped project may reject a heartbeat. Read its state to show
        // the actual outcome and leave starting a new task to the visitor.
        if (![404, 409].includes((error as { status?: number }).status ?? 0)) throw error;
        const latest = await actions.check();
        if (!current) return;
        if (latest.state === 'READY' || latest.state === 'STARTING' || latest.state === 'HEALTH_CHECKING') {
          failed();
        } else {
          clearTimeout(poll);
          setState(latest);
        }
        return;
      }
      if (current) scheduleHeartbeat(active);
    }

    function scheduleHeartbeat(active: Session) {
      renew = setTimeout(() => { void keepAlive(active).catch(failed); }, active.heartbeatIntervalSeconds * 1000);
    }

    actions.launch().then(({ session: active, status }) => {
      if (!current) return;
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

  function dismiss() {
    dialog.current?.close();
    onClose();
  }

  function retry() {
    if (submitting) return;
    setCollapsed(false);
    setSubmitting(true);
    setState({ state: 'STARTING' });
    setAttempt(value => value + 1);
  }

  return <ProjectPreviewView
    dialog={dialog} project={project} portfolioName={portfolioName} state={state} collapsed={collapsed}
    onToggle={() => setCollapsed(value => !value)} onClose={dismiss} onRetry={retry} inline={inline}
  />;
}

export function ProjectPreviewView({ dialog, project, portfolioName, state, collapsed, onToggle, onClose, onRetry, inline = false }: {
  dialog?: RefObject<HTMLDialogElement | null>;
  project: Project;
  portfolioName: string;
  state: RuntimeStatus;
  collapsed: boolean;
  onToggle: () => void;
  onClose: () => void;
  onRetry: () => void;
  inline?: boolean;
}) {
  const headerId = useId();
  const inlineRef = useRef<HTMLDivElement>(null);
  const [fullScreen, setFullScreen] = useState(false);
  const [fullScreenError, setFullScreenError] = useState(false);
  useEffect(() => {
    const update = () => setFullScreen(document.fullscreenElement === inlineRef.current);
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  async function toggleFullScreen() {
    try {
      if (document.fullscreenElement === inlineRef.current) await document.exitFullscreen();
      else await inlineRef.current?.requestFullscreen();
      setFullScreenError(false);
    } catch {
      setFullScreenError(true);
    }
  }
  const projectName = project.name?.trim() || 'Project preview';
  const starting = state.state === 'STARTING' || state.state === 'HEALTH_CHECKING';
  const url = state.state === 'READY' ? state.url : undefined;
  const retracted = Boolean(url && collapsed);
  const message = url ? 'Ready' : ({
    STARTING: 'Starting…',
    HEALTH_CHECKING: 'Checking project health…',
    DOMAIN_PENDING: 'This project’s preview address is still being set up.',
    TIMEOUT: 'The project took too long to start.',
    STOPPED: 'The preview has stopped.',
    STOPPING: 'The preview is stopping.',
  }[state.state] ?? 'Could not launch this project.');

  if (inline) return <div ref={inlineRef} className="public-inline-preview" aria-label={`${projectName} live preview`}>
    <div className="public-inline-preview-bar">
      <span className="public-project-state" role={url || starting ? 'status' : 'alert'}>{message}</span>
      <div className="public-inline-preview-actions">
        {url && <button type="button" className="button button-outline" onClick={() => void toggleFullScreen()}>
          {fullScreen ? 'Exit full screen' : 'Full screen'}</button>}
        <button type="button" className="button button-outline" onClick={() => {
          if (document.fullscreenElement === inlineRef.current) void document.exitFullscreen();
          onClose();
        }}>Hide preview</button>
      </div>
    </div>
    {fullScreenError && <p role="alert">Full screen is unavailable in this browser.</p>}
    {url ? <iframe title={projectName} src={url}
      sandbox="allow-scripts allow-forms allow-same-origin" referrerPolicy="no-referrer" allowFullScreen />
      : starting ? <p role="status">Preparing the live project…</p>
        : <button type="button" className="button button-primary" onClick={onRetry}>Try again</button>}
  </div>;

  return <dialog ref={dialog} className={`public-project-dialog${retracted ? ' preview-header-retracted' : ''}`}
    aria-label={`${projectName} · ${portfolioName}`}
    onCancel={event => { event.preventDefault(); onClose(); }}>
    <header className="public-project-header">
      <div id={headerId} className="public-project-header-content" hidden={retracted}>
        <button type="button" className="button button-outline" onClick={onClose}>Back to portfolio</button>
        <div className="public-project-identity">
          <strong>{projectName}</strong>
          <span>{portfolioName}</span>
        </div>
        <span className="public-project-state" role={url || starting ? 'status' : 'alert'}>{message}</span>
      </div>
      {url && <button type="button" className="button button-outline public-project-toggle"
        aria-controls={headerId} aria-expanded={!retracted} onClick={onToggle}>
        {retracted ? 'Show header' : 'Hide header'}
      </button>}
    </header>
    {url ? <iframe title={projectName} src={url}
      sandbox="allow-scripts allow-forms allow-same-origin" referrerPolicy="no-referrer" />
      : !starting && <button type="button" className="button button-primary preview-retry" onClick={onRetry}>
        Try launch again
      </button>}
  </dialog>;
}
