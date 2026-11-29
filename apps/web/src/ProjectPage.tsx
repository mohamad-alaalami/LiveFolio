import React, { useEffect, useRef, useState, type ReactNode } from 'react';
import { mediaUrl, webUrl, type PortfolioContent } from './PortfolioTemplate';
import { startingStates, useProjectRuntime, type PreviewApi, type RuntimeStatus } from './PublicProjectPreview';
import { Icon } from './ui/Icon';
import { darkTemplate } from './templates';

type Project = NonNullable<PortfolioContent['projects']>[number];
type IconName = React.ComponentProps<typeof Icon>['name'];
export type Configuration = { activationMode: string; autoStartProjectIds: string[] };
export type PageLink = { key: string; label: string; href: string; onClick?: (event: React.MouseEvent<HTMLAnchorElement>) => void };
type Status = { text: string; tone: 'live' | 'busy' | 'video' | 'idle' | 'off' };

// A project's own page (live projects, and projects with a demo video): a slim bar on top
// and the project filling the rest.
export function ProjectPageFrame({ as: Tag = 'main', template, projectName, portfolioName, back, repositoryUrl, status, fullScreen = false, children }: {
  as?: 'main' | 'div';
  template?: string;
  projectName: string;
  portfolioName: string;
  back: ReactNode;
  repositoryUrl?: string | null;
  status?: Status;
  fullScreen?: boolean;
  children: ReactNode;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const [isFullScreen, setIsFullScreen] = useState(false);
  const [fullScreenError, setFullScreenError] = useState(false);
  useEffect(() => {
    const update = () => setIsFullScreen(Boolean(stage.current) && document.fullscreenElement === stage.current);
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  async function toggleFullScreen() {
    try {
      if (document.fullscreenElement === stage.current) await document.exitFullscreen();
      else await stage.current?.requestFullscreen();
      setFullScreenError(false);
    } catch {
      setFullScreenError(true);
    }
  }
  const repo = webUrl(repositoryUrl);
  return <Tag id={Tag === 'main' ? 'main' : undefined} className="project-page"
    data-theme={darkTemplate(template) ? 'dark' : 'light'} aria-label={`${projectName} · ${portfolioName}`}>
    <header className="project-bar">
      <div className="project-bar-back">{back}</div>
      <div className="project-bar-identity">
        <strong>{projectName}</strong>
        <span>{portfolioName}</span>
      </div>
      <div className="project-bar-actions">
        {status && <span className="project-bar-status" data-tone={status.tone} role="status">{status.text}</span>}
        {repo && <a className="project-bar-button" href={repo} target="_blank" rel="noopener noreferrer">
          <Icon name="github" size={15} /><span>GitHub</span></a>}
        {fullScreen && <button type="button" className="project-bar-button" onClick={() => void toggleFullScreen()}>
          <Icon name="monitor" size={15} /><span>Full screen</span></button>}
      </div>
    </header>
    {fullScreenError && <p role="alert" className="project-bar-error">Full screen is unavailable in this browser.</p>}
    <div ref={stage} className="project-stage">
      {children}
      {isFullScreen && <button type="button" className="project-stage-exit" onClick={() => void toggleFullScreen()}>Exit full screen</button>}
    </div>
  </Tag>;
}

// A message that still gives the visitor something to do: what happened, what to try,
// and where else to go.
export function DemoNotice({ icon, tone = 'neutral', title, children, actions, links, linksTitle }: {
  icon: IconName;
  tone?: 'neutral' | 'warning';
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  links?: PageLink[];
  linksTitle?: string;
}) {
  return <div className="demo-notice" data-tone={tone}>
    <div className="demo-notice-card">
      <span className="demo-notice-icon" aria-hidden="true"><Icon name={icon} size={22} /></span>
      <h1>{title}</h1>
      {children && <div className="demo-notice-body">{children}</div>}
      {actions && <div className="demo-notice-actions">{actions}</div>}
      {links && links.length > 0 && <nav className="demo-notice-more" aria-label={linksTitle}>
        <h2>{linksTitle}</h2>
        <ul>{links.map(link => <li key={link.key}>
          <a href={link.href} onClick={link.onClick}>{link.label}<span aria-hidden="true">→</span></a>
        </li>)}</ul>
      </nav>}
    </div>
  </div>;
}

const stepRanges: [number, number, number][] = [[2, 18, 3], [18, 80, 25], [80, 97, 8]];

// Real states move the steps (STARTING, HEALTH_CHECKING); between updates the bar keeps
// easing toward the end of the current step, so the visitor always sees movement.
export function LaunchProgress({ state, projectName, onWatchVideo }: {
  state: RuntimeStatus;
  projectName: string;
  onWatchVideo?: () => void;
}) {
  const began = useRef(Date.now());
  const reached = useRef({ step: 0, at: Date.now() });
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, []);
  const elapsed = Math.max(0, (now - began.current) / 1000);
  const addressPending = state.state === 'DOMAIN_PENDING';
  const step = Math.max(reached.current.step,
    state.state === 'HEALTH_CHECKING' ? 2 : addressPending || elapsed < 6 ? 0 : 1);
  if (step > reached.current.step) reached.current = { step, at: now };
  const inStep = Math.max(0, (now - reached.current.at) / 1000);
  const [low, high, pace] = addressPending ? [2, 30, 90] : stepRanges[step];
  const value = Math.round(low + (high - low) * (1 - Math.exp(-inStep / pace)));
  const labels = [addressPending ? 'Setting up the project’s address' : 'Reserving a server', 'Starting the app', 'Making sure it responds'];
  const seconds = Math.round(elapsed);
  const note = addressPending
    ? 'This happens only the first time a project is opened. It can take a few minutes, and the demo opens by itself.'
    : elapsed > 45 ? `Taking a little longer than usual. Still working… (${seconds}s)`
      : `${seconds}s · Usually ready within a minute.`;

  return <div className="launch-progress">
    <div className="launch-progress-card">
      <p className="launch-progress-eyebrow">Live demo</p>
      <h1>Starting {projectName}</h1>
      <div className="launch-progress-bar" role="progressbar" aria-label={`Starting ${projectName}`}
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={value} aria-valuetext={`${labels[step]}, ${value}%`}>
        <span style={{ width: `${value}%` }} />
      </div>
      <ol className="launch-steps">
        {labels.map((label, index) => <li key={index} data-state={index < step ? 'done' : index === step ? 'current' : 'todo'}
          aria-current={index === step ? 'step' : undefined}>
          <span className="launch-step-mark" aria-hidden="true">{index < step ? <Icon name="check" size={12} /> : index + 1}</span>
          {label}
        </li>)}
      </ol>
      <p className="lf-visually-hidden" aria-live="polite">{labels[step]}</p>
      <p className="launch-progress-note">{note}</p>
      {onWatchVideo && <button type="button" className="button button-outline" onClick={onWatchVideo}>
        <Icon name="play" size={14} />Watch the demo video while you wait
      </button>}
    </div>
  </div>;
}

function RecordedDemo({ src, name, note, action }: { src: string; name: string; note?: string; action?: ReactNode }) {
  return <div className="demo-video">
    {note && <div className="demo-video-note"><Icon name="video" size={15} /><span>{note}</span>{action}</div>}
    <video src={src} controls playsInline preload="metadata" aria-label={`Recorded demo of ${name}`} />
  </div>;
}

const failures: Record<string, [string, string, string]> = {
  TIMEOUT: ['The demo is taking too long to start', 'It may be busy right now. Trying again usually works.', 'Try again'],
  STOPPED: ['The demo went to sleep', 'Live demos shut down after a while without visitors, to save resources. Start it again whenever you like.', 'Start it again'],
  STOPPING: ['The demo is shutting down', 'Give it a moment, then start it again.', 'Start it again'],
};
// The owner's demo account, shown beside Launch with copy buttons.
function DemoLogin({ username, password }: { username?: string; password?: string }) {
  const [copied, setCopied] = useState('');
  if (!username?.trim() && !password?.trim()) return null;
  async function copy(label: string, value: string) {
    try { await navigator.clipboard.writeText(value); setCopied(label); setTimeout(() => setCopied(''), 1500); } catch { /* select by hand */ }
  }
  return <dl className="demo-login" aria-label="Demo login">
    {[['Username', username], ['Password', password]].filter(([, value]) => value?.trim()).map(([label, value]) =>
      <div key={label}><dt>{label}</dt><dd><code translate="no">{value}</code>
        <button type="button" className="button button-outline demo-login-copy" onClick={() => void copy(label!, value!)}>
          {copied === label ? 'Copied' : 'Copy'}</button></dd></div>)}
  </dl>;
}

const failure: [string, string, string] = ['The demo couldn’t start', 'Something went wrong while starting it. This is usually temporary.', 'Try again'];

export function PublicProjectPage({ project, content, label, configuration, configurationError, onRetrySettings, preview, back, others }: {
  project?: Project;
  content: PortfolioContent;
  label: string;
  configuration?: Configuration;
  configurationError?: boolean;
  onRetrySettings: () => void;
  preview: PreviewApi;
  back: PageLink;
  others: PageLink[];
}) {
  const portfolioName = content.name?.trim() || label;
  const name = project?.name?.trim() || 'Project';
  const video = mediaUrl(project?.videoUrl);
  const disabled = configuration?.activationMode === 'DISABLED';
  const runnable = Boolean(project?.canLaunch && configuration && !disabled);
  const autoStart = Boolean(project && configuration?.autoStartProjectIds.includes(project.id));
  const [requested, setRequested] = useState(false);
  const [watching, setWatching] = useState(false);
  // Once the visitor picks the video or the progress view themselves, we stop choosing for them.
  const [chose, setChose] = useState(false);
  const runtime = useProjectRuntime(preview, project?.id, runnable && (autoStart || requested));
  const current = runtime.state.state;
  const url = current === 'READY' ? runtime.state.url : undefined;
  const starting = current !== 'IDLE' && !url && (runtime.submitting || startingStates.includes(current));
  const failed = current !== 'IDLE' && !url && !starting;
  // While the demo starts, its video plays; when the demo is ready the visitor switches over.
  if (video && starting && !chose && !watching) setWatching(true);
  const choose = (value: boolean) => { setChose(true); setWatching(value); };

  useEffect(() => {
    const previous = document.title;
    document.title = `${name} · ${portfolioName}`;
    return () => { document.title = previous; };
  }, [name, portfolioName]);

  const backLink = <a className="project-bar-back-link" href={back.href} onClick={back.onClick}>
    <span aria-hidden="true">←</span> Back to portfolio</a>;
  const backButton = <a className="button button-outline" href={back.href} onClick={back.onClick}>Back to portfolio</a>;
  const repo = webUrl(project?.repositoryUrl);
  const repoButton = repo && <a className="button button-outline" href={repo} target="_blank" rel="noopener noreferrer">
    <Icon name="github" size={15} />View the code</a>;
  const more = { links: others, linksTitle: `More from ${portfolioName}` };

  let status: Status | undefined;
  let fullScreen = false;
  let stage: ReactNode;

  if (!project) {
    status = { text: 'Not found', tone: 'off' };
    stage = <DemoNotice icon="search" title="This project isn’t here" actions={backButton} {...more}>
      <p>That address doesn’t match a project in {portfolioName}’s portfolio. It may have been renamed.</p>
    </DemoNotice>;
  } else if (project.kind !== 'live') {
    // A regular project's page exists for its demo video, which plays here instead of on the main page.
    if (video) {
      status = { text: 'Demo video', tone: 'video' };
      fullScreen = true;
      stage = <RecordedDemo src={video} name={name} />;
    } else {
      status = { text: 'Unavailable', tone: 'off' };
      stage = <DemoNotice icon="video" title="This demo video isn’t here" actions={<>{backButton}{repoButton}</>} {...more}>
        <p>It may have been removed. You can still explore {portfolioName}’s other projects.</p>
      </DemoNotice>;
    }
  } else if (url && !watching) {
    status = { text: 'Live', tone: 'live' };
    fullScreen = true;
    stage = <iframe title={name} src={url} sandbox="allow-scripts allow-forms allow-same-origin"
      referrerPolicy="no-referrer" allowFullScreen />;
  } else if (watching && video && !failed) {
    status = url ? { text: 'Live demo ready', tone: 'live' } : starting ? { text: 'Starting…', tone: 'busy' } : { text: 'Demo video', tone: 'video' };
    fullScreen = true;
    stage = <RecordedDemo src={video} name={name}
      note={url ? 'The interactive demo is ready.' : starting ? 'The interactive demo is starting. You can switch to it when it’s ready.' : undefined}
      action={url ? <button type="button" className="button button-primary" onClick={() => choose(false)}>
        <Icon name="play" size={14} />Show the interactive demo</button>
        : starting ? <button type="button" className="button button-outline" onClick={() => choose(false)}>Show progress</button>
          : runnable ? <button type="button" className="button button-primary" onClick={() => setRequested(true)}>
            <Icon name="play" size={14} />Launch live demo</button>
            : undefined} />;
  } else if (starting) {
    status = { text: 'Starting…', tone: 'busy' };
    stage = <LaunchProgress state={runtime.state} projectName={name} onWatchVideo={video ? () => choose(true) : undefined} />;
  } else if (!project.canLaunch || disabled || configurationError || failed) {
    const [title, body, retryLabel] = !project.canLaunch
      ? ['This live demo isn’t available right now', `You can still look at the code, or explore ${portfolioName}’s other projects.`, '']
      : disabled ? ['Live demos are paused', 'The live version of this project isn’t running right now.', '']
        : configurationError ? ['We couldn’t check this demo', 'The demo service didn’t answer. This is usually temporary.', 'Try again']
          : failures[current] ?? failure;
    const retry = configurationError ? onRetrySettings : failed ? runtime.retry : undefined;
    const retryButton = retry && retryLabel && <button type="button" className="button button-primary"
      disabled={runtime.submitting} onClick={retry}><Icon name="retry" size={14} />{retryLabel}</button>;
    if (video) {
      status = { text: 'Recorded demo', tone: 'video' };
      fullScreen = true;
      stage = <RecordedDemo src={video} name={name} note={`${title}. Here’s a recorded demo instead.`} action={retryButton || undefined} />;
    } else {
      status = { text: 'Unavailable', tone: 'off' };
      stage = <DemoNotice icon={!project.canLaunch ? 'container' : 'alert'} tone={failed || configurationError ? 'warning' : 'neutral'}
        title={title} actions={<>{retryButton}{backButton}{repoButton}</>} {...more}>
        <p>{body}</p>
        {project.description?.trim() && <p className="demo-notice-description">{project.description}</p>}
      </DemoNotice>;
    }
  } else if (!configuration) {
    status = { text: 'Checking…', tone: 'busy' };
    stage = <div className="demo-loading" role="status"><span className="demo-loading-dot" aria-hidden="true" />Checking the live demo…</div>;
  } else {
    status = { text: 'Ready to launch', tone: 'idle' };
    stage = <DemoNotice icon="play" title={`Try ${name} live`}
      actions={<>
        <button type="button" className="button button-primary" onClick={() => setRequested(true)}>
          <Icon name="play" size={14} />Launch live demo</button>
        {video && <button type="button" className="button button-outline" onClick={() => choose(true)}>
          <Icon name="video" size={14} />Watch demo video</button>}
        {repoButton}
      </>}>
      {project.description?.trim() ? <p>{project.description}</p> : <p>Run the real project right here in your browser.</p>}
      <DemoLogin username={project.demoUsername} password={project.demoPassword} />
      <p className="demo-notice-hint">It usually starts within a minute.</p>
    </DemoNotice>;
  }

  return <ProjectPageFrame template={content.template} projectName={name} portfolioName={portfolioName}
    back={backLink} repositoryUrl={project?.repositoryUrl} status={status} fullScreen={fullScreen}>
    {stage}
  </ProjectPageFrame>;
}
