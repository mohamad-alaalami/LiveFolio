import { useEffect, useRef, useState } from 'react';

type Session = {
  visitorSessionId: string;
  heartbeatIntervalSeconds: number;
  startupTimeoutSeconds: number;
};
export type RuntimeStatus = { state: string; url?: string };
type Launched = { status: RuntimeStatus; session: Session | null };

async function request<T>(path: string, method: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method, cache: 'no-store', signal: AbortSignal.timeout(15000),
    ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  });
  if (!response.ok) throw Object.assign(new Error('Preview request failed'), { status: response.status });
  return response.status === 204 ? undefined as T : response.json();
}

export type PreviewApi = ReturnType<typeof usePublicPreview>;

// One visitor session for the whole portfolio, its main page and its project pages.
// Opening any page of the portfolio registers the visit, which is what prewarms
// projects when the administrator's start setting says so.
export function usePublicPreview(label: string, enabled: boolean) {
  const base = '/api/public/portfolios/' + encodeURIComponent(label) + '/preview';
  const visitId = useRef<string>(undefined);
  const pending = useRef<Promise<Session | null>>(undefined);
  const released = useRef<Promise<void>>(undefined);
  const active = useRef<{ projectId: string; launch: Promise<Launched>; heartbeat?: Promise<void> }>(undefined);

  function visit(refresh = false) {
    if (pending.current && !refresh) return pending.current;
    visitId.current ??= crypto.randomUUID();
    pending.current = request<Session | null>(base + '/visit', 'POST', { requestId: visitId.current })
      .catch(error => { pending.current = undefined; throw error; });
    return pending.current;
  }

  useEffect(() => {
    if (!enabled) return;
    function prewarm() {
      if (document.visibilityState === 'visible') {
        document.removeEventListener('visibilitychange', prewarm);
        void visit().catch(() => undefined);
      }
    }
    document.addEventListener('visibilitychange', prewarm);
    prewarm();
    return () => document.removeEventListener('visibilitychange', prewarm);
  }, [enabled, base]);

  function sendHeartbeat(session: Session, projectId: string | null) {
    return request<void>(base + '/heartbeat', 'PUT', {
      visitorSessionId: session.visitorSessionId, activeProjectId: projectId,
    });
  }

  async function launchProject(projectId: string): Promise<Launched> {
    await released.current;
    const projectPath = base + '/projects/' + encodeURIComponent(projectId);
    const requestId = crypto.randomUUID();
    let session = await (pending.current ?? visit());
    if (!session) session = await visit(true);
    if (!session) return { status: { state: 'DOMAIN_PENDING' }, session };
    const start = (current: Session) => request<RuntimeStatus>(projectPath + '/launch', 'POST', {
      requestId, visitorSessionId: current.visitorSessionId,
    });
    const status = await start(session).catch(async error => {
      // A visitor may leave the tab idle longer than the configured session lifetime.
      if (error.status !== 404 && error.status !== 403) throw error;
      session = await visit(true);
      if (!session) return { state: 'UNAVAILABLE' };
      return start(session);
    });
    return { session, status };
  }

  return {
    launch(projectId: string) {
      const launch = launchProject(projectId);
      active.current = { projectId, launch };
      return launch;
    },
    heartbeat(session: Session, projectId: string) {
      const beat = sendHeartbeat(session, projectId);
      if (active.current?.projectId === projectId) active.current.heartbeat = beat;
      return beat;
    },
    check(projectId: string) {
      return request<RuntimeStatus>(base + '/projects/' + encodeURIComponent(projectId) + '/status', 'GET');
    },
    // Leaving a project page tells the runtime the visitor is no longer using it.
    release(projectId: string) {
      const current = active.current;
      if (!current || current.projectId !== projectId) return;
      active.current = undefined;
      released.current = current.launch.then(async result => {
        await current.heartbeat?.catch(() => undefined);
        if (result.session) await sendHeartbeat(result.session, null);
      }).catch(() => undefined);
    },
  };
}

export const startingStates = ['STARTING', 'HEALTH_CHECKING', 'DOMAIN_PENDING'];

// Runs one project while `active`: launch, poll until it answers, keep it alive with
// heartbeats, and release it when the page closes. IDLE until then.
export function useProjectRuntime(api: PreviewApi, projectId: string | undefined, active: boolean) {
  const latest = useRef(api);
  latest.current = api;
  const [state, setState] = useState<RuntimeStatus>({ state: active ? 'STARTING' : 'IDLE' });
  const [attempt, setAttempt] = useState(0);
  const [submitting, setSubmitting] = useState(active);

  useEffect(() => {
    if (!active || !projectId) {
      setState({ state: 'IDLE' });
      setSubmitting(false);
      return;
    }
    const id = projectId;
    let current = true;
    let poll: ReturnType<typeof setTimeout>;
    let renew: ReturnType<typeof setTimeout>;
    const actions = {
      launch: () => latest.current.launch(id),
      heartbeat: (session: Session) => latest.current.heartbeat(session, id),
      check: () => latest.current.check(id),
    };
    setSubmitting(true);
    setState({ state: 'STARTING' });

    function update(session: Session, result: RuntimeStatus, deadline: number) {
      if (!current) return;
      if (result.state === 'STARTING' || result.state === 'HEALTH_CHECKING') {
        if (Date.now() >= deadline) {
          setState({ state: 'TIMEOUT' });
          clearTimeout(renew);
          return;
        }
        poll = setTimeout(() => {
          actions.check().then(next => update(session, next, deadline)).catch(failed);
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

    async function keepAlive(session: Session) {
      try {
        await actions.heartbeat(session);
      } catch (error) {
        // A stopped project may reject a heartbeat. Read its state to show
        // the actual outcome and leave starting a new task to the visitor.
        if (![404, 409].includes((error as { status?: number }).status ?? 0)) throw error;
        const last = await actions.check();
        if (!current) return;
        if (startingStates.includes(last.state) || last.state === 'READY') failed();
        else {
          clearTimeout(poll);
          setState(last);
        }
        return;
      }
      if (current) scheduleHeartbeat(session);
    }

    function scheduleHeartbeat(session: Session) {
      renew = setTimeout(() => { void keepAlive(session).catch(failed); }, session.heartbeatIntervalSeconds * 1000);
    }

    const setupDeadline = Date.now() + 10 * 60 * 1000;
    function begin() {
      actions.launch().then(({ session, status }) => {
        if (!current) return;
        if (status.state === 'DOMAIN_PENDING') {
          setState(Date.now() >= setupDeadline ? { state: 'TIMEOUT' } : status);
          if (Date.now() < setupDeadline) poll = setTimeout(begin, 5000);
          return;
        }
        if (session) {
          scheduleHeartbeat(session);
          update(session, status, Date.now() + session.startupTimeoutSeconds * 1000);
        } else {
          setState(status);
        }
      }).catch(failed).finally(() => {
        if (current) setSubmitting(false);
      });
    }
    begin();

    return () => {
      current = false;
      clearTimeout(poll);
      clearTimeout(renew);
      latest.current.release(id);
    };
  }, [active, projectId, attempt]);

  return {
    state,
    submitting,
    retry() {
      if (!submitting) setAttempt(value => value + 1);
    },
  };
}
