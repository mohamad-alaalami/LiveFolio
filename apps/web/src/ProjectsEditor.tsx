import { ProjectEnvironment } from './ProjectEnvironment';
import { AiDemoVideo } from './AiDemoVideo';
import React, { useEffect, useId, useRef, useState } from 'react';
import { Icon } from './ui/Icon';
import { portraitError } from './personalFields.js';
import { GithubConnectButton, useGithubToken } from './GithubConnect';
import { LumiAvatar, LumiHelper } from './Lumi';
import { DemoTips, demoTipsFirstVisit, demoTipsOff, type RepoSettings } from './DemoTips';

export type Project = {
  id: string;
  name?: string;
  description?: string;
  kind: 'regular' | 'live';
  repositoryUrl?: string | null;
  screenshotUrl?: string | null;
  hasVideo?: boolean;
  aiVideoJobId?: string;
  hasImage?: boolean;
  imageAlt?: string;
  siteUrl?: string | null;
  demoUsername?: string;
  demoPassword?: string;
  imageVersion?: number;
  videoVersion?: number;
  hasDeployment?: boolean;
  source?: {
    revision: string;
    dockerfilePath: string;
    containerPort: number;
    healthCheckPath: string;
  } | null;
};

const path = '/api/portfolio/projects';
const maxVideoBytes = 500_000_000;
type SettingRow = { id: number; name: string; value: string };

export function useProjects(accessToken?: string) {
  const [projects, setProjects] = useState<Project[]>();
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const refresh = () => setAttempt(value => value + 1);
    window.addEventListener('livefolio-video-added', refresh);
    return () => window.removeEventListener('livefolio-video-added', refresh);
  }, []);

  useEffect(() => {
    if (!accessToken) return;
    const controller = new AbortController();
    fetch(path, {
      headers: { Authorization: `Bearer ${accessToken}` },
      signal: controller.signal,
      cache: 'no-store',
    }).then(async response => {
      if (!response.ok) throw new Error();
      const saved: Project[] = await response.json();
      setProjects(previous => saved.map(project => {
        const before = previous?.find(item => item.id === project.id);
        return { ...project, videoVersion: (before?.videoVersion ?? 0) + (before && before.aiVideoJobId !== project.aiVideoJobId ? 1 : 0) };
      }));
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [accessToken, attempt]);

  async function change(method: 'POST' | 'PUT' | 'DELETE', id?: string, body?: object) {
    const response = await fetch(id ? `${path}/${id}` : path, {
      method,
      headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) return { status: response.status };
    if (method === 'DELETE') {
      setProjects(previous => previous?.filter(project => project.id !== id));
      return { status: response.status };
    } else {
      const saved: Project = await response.json();
      setProjects(previous => id
        ? previous?.map(project => project.id === id ? saved : project)
        : [...(previous ?? []), saved]);
      return { status: response.status, saved };
    }
  }

  async function changeVideo(id: string, file?: File) {
    const response = await fetch(`${path}/${id}/video`, {
      method: file ? 'PUT' : 'DELETE',
      headers: { Authorization: `Bearer ${accessToken}`, ...(file && { 'Content-Type': file.type }) },
      body: file,
    });
    if (!response.ok) throw new Error(response.status === 503
      ? 'Video storage is unavailable. Try again later.'
      : 'Could not update the video. Check that it is a valid MP4 or WebM up to 500 MB.');
    setProjects(previous => previous?.map(project => project.id === id
      ? { ...project, hasVideo: Boolean(file), videoVersion: (project.videoVersion ?? 0) + 1 } : project));
  }

  function markDeployed(id: string) {
    setProjects(previous => previous?.some(project => project.id === id && !project.hasDeployment)
      ? previous.map(project => project.id === id ? { ...project, hasDeployment: true } : project)
      : previous);
  }

  // For the image row, which talks to its own endpoints and reports what changed.
  function patchProject(id: string, fields: Partial<Project>) {
    setProjects(previous => previous?.map(project => project.id === id ? { ...project, ...fields } : project));
  }

  return { projects, error, change, changeVideo, patchProject, markDeployed, retry: () => { setError(false); setAttempt(value => value + 1); } };
}

// Project images are private until published: load each one with the owner's token so the
// editor card and the studio preview can show it. Keyed by id and upload version.
export function useProjectImages(projects: Project[] | undefined, accessToken?: string) {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const wanted = (projects ?? []).filter(project => project.hasImage)
    .map(project => `${project.id}:${project.imageVersion ?? 0}`).join(',');
  useEffect(() => {
    if (!accessToken || !wanted) { setUrls({}); return; }
    const controller = new AbortController();
    const created: string[] = [];
    Promise.all(wanted.split(',').map(async entry => {
      const id = entry.split(':')[0];
      const response = await fetch(`${path}/${id}/image`, {
        headers: { Authorization: `Bearer ${accessToken}` }, cache: 'no-store', signal: controller.signal,
      });
      if (!response.ok) return null;
      if (response.headers.get('Content-Type')?.includes('application/json')) return [id, (await response.json()).url] as const;
      const url = URL.createObjectURL(await response.blob());
      created.push(url);
      return [id, url] as const;
    })).then(pairs => {
      if (!controller.signal.aborted) setUrls(Object.fromEntries(pairs.filter(pair => pair !== null)));
    }).catch(() => undefined);
    return () => { controller.abort(); created.forEach(url => URL.revokeObjectURL(url)); };
  }, [wanted, accessToken]);
  return urls;
}

export function ProjectsEditor({ projects, change, changeVideo, patchProject, imageUrls = {}, accessToken, onPreview, active = true }: {
  active?: boolean;
  projects: Project[];
  onPreview: (project: Project | undefined) => void;
  change: ReturnType<typeof useProjects>['change'];
  changeVideo: ReturnType<typeof useProjects>['changeVideo'];
  patchProject: ReturnType<typeof useProjects>['patchProject'];
  imageUrls?: Record<string, string>;
  accessToken?: string;
}) {
  const [selected, setSelected] = useState<Project | 'new'>();
  const [kind, setKind] = useState<Project['kind']>('regular');
  const [tipsOpen, setTipsOpen] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);
  const [descriptionDraft, setDescriptionDraft] = useState('');
  const [repositoryDraft, setRepositoryDraft] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [draftEnvironment, setDraftEnvironment] = useState<SettingRow[]>([]);
  const [draftSettingsPending, setDraftSettingsPending] = useState(false);
  const [settingsVersion, setSettingsVersion] = useState(0);
  const [pendingVideo, setPendingVideo] = useState<File>();
  const nextSettingId = useRef(0);
  const secretRequestId = useRef<string | undefined>(undefined);
  const project = selected === 'new' ? undefined : selected;

  // Lumi's demo tips: once the first time Projects opens, and when a project turns Live.
  useEffect(() => { if (active && demoTipsFirstVisit()) setTipsOpen(true); }, [active]);
  function chooseKind(next: Project['kind']) {
    setKind(next);
    if (next === 'live' && kind !== 'live' && !demoTipsOff()) setTipsOpen(true);
  }
  // What "Check my repo" reads: the form as it is now, even before it is saved.
  function repoSettings(): RepoSettings | null {
    if (!formRef.current) return null;
    const data = new FormData(formRef.current);
    const value = (key: string) => String(data.get(key) ?? '').trim();
    const repositoryUrl = githubUrl(value('repository'));
    if (!repositoryUrl || !value('revision')) return null;
    return { repositoryUrl, revision: value('revision'), dockerfilePath: value('dockerfilePath') || 'Dockerfile',
      containerPort: Number(value('containerPort')) || 8000, healthCheckPath: value('healthCheckPath') || '/' };
  }
  const typeId = useId();

  function open(next: Project | 'new') {
    setMessage('');
    setConfirmRemove(false);
    setKind(next === 'new' ? 'regular' : next.kind);
    setDescriptionDraft(next === 'new' ? '' : (next.description ?? ''));
    setRepositoryDraft(next === 'new' ? '' : (next.repositoryUrl ?? ''));
    setDraftEnvironment([]);
    setPendingVideo(undefined);
    setDraftSettingsPending(next === 'new');
    secretRequestId.current = undefined;
    setSelected(next);
    onPreview(undefined);
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = (key: string) => String(data.get(key) ?? '').trim();
    const body = {
      name: value('name'), description: value('description'), kind,
      repositoryUrl: githubUrl(value('repository')) || null,
      screenshotUrl: project?.screenshotUrl ?? null,
      siteUrl: value('siteUrl') || null,
      demoUsername: kind === 'live' ? value('demoUsername') : '',
      demoPassword: kind === 'live' ? value('demoPassword') : '',
      source: kind === 'live' ? {
        revision: value('revision'), dockerfilePath: value('dockerfilePath'),
        containerPort: Number(value('containerPort')), healthCheckPath: value('healthCheckPath'),
      } : null,
    };
    if (!body.name || (kind === 'live' && (!body.source?.revision || !body.source.dockerfilePath))) {
      setMessage('Enter a project name and complete the required live project fields.');
      return;
    }
    const settingNames = draftEnvironment.map(row => row.name);
    if (new Set(settingNames).size !== settingNames.length) {
      setMessage('Each environment variable needs a different name.');
      return;
    }
    await save(project ? 'PUT' : 'POST', body);
  }

  async function save(method: 'POST' | 'PUT' | 'DELETE', body?: object) {
    if (busy) return;
    setBusy(true);
    setMessage('');
    try {
      const { status, saved } = await change(method, project?.id, body);
      if (status >= 200 && status < 300) {
        onPreview(undefined);
        if (saved && pendingVideo) {
          try {
            await changeVideo(saved.id, pendingVideo);
            setPendingVideo(undefined);
          } catch {
            setSelected(saved);
            setMessage('Project saved, but its video did not upload. The selected file is still here. Press Save project to retry.');
            return;
          }
        }
        if (saved?.kind === 'live' && draftSettingsPending && draftEnvironment.length) {
          try {
            await saveDraftSettings(saved.id);
            setDraftSettingsPending(false);
            setDraftEnvironment([]);
            setSettingsVersion(version => version + 1);
            setSelected(undefined);
            setMessage('Project and environment settings saved. Publish the portfolio to build it.');
          } catch {
            setSelected(saved);
            setMessage('Project saved, but its environment settings could not be saved. Your entries are still here. Press Save project to retry before deploying.');
          }
        } else {
          setDraftSettingsPending(false);
          setSelected(undefined);
          setMessage(method === 'DELETE' ? 'Project removed from your draft.'
            : saved?.kind === 'live' ? 'Project saved. Environment variables are optional. Publish the portfolio to build it.'
              : 'Project saved.');
        }
      } else if (status === 422) {
        setMessage('Check the links and build settings. Live projects need a GitHub repository URL and a Dockerfile path inside it.');
      } else if (status === 409) {
        setMessage('This project has a deployment and cannot be changed to regular here.');
      } else {
        setMessage('Could not update the project. Try again.');
      }
    } catch {
      setMessage('Could not update the project. Try again.');
    } finally {
      setBusy(false);
    }
  }

  async function saveDraftSettings(projectId: string) {
    const names = draftEnvironment.map(row => row.name);
    if (new Set(names).size !== names.length) throw new Error('Duplicate environment name');
    const headers = { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' };
    secretRequestId.current ??= crypto.randomUUID();
    const response = await fetch(`${path}/${projectId}/environment`, {
      method: 'PUT', headers,
      body: JSON.stringify({ requestId: secretRequestId.current,
        values: Object.fromEntries(draftEnvironment.map(row => [row.name, row.value])) }),
    });
    if (!response.ok) throw new Error('Could not save environment variables');
    secretRequestId.current = undefined;
  }

  function editSettings(rows: SettingRow[]) {
    setDraftSettingsPending(true);
    setDraftEnvironment(rows);
    secretRequestId.current = undefined;
  }

  async function updateVideo(id: string, file?: File) {
    setMessage('');
    if (file && (!['video/mp4', 'video/webm'].includes(file.type) || file.size === 0 || file.size > maxVideoBytes)) {
      setMessage('Choose an MP4 or WebM file up to 500 MB.');
      return;
    }
    setBusy(true);
    try {
      await changeVideo(id, file);
      setSelected(previous => previous && previous !== 'new' && previous.id === id
        ? { ...previous, hasVideo: Boolean(file), videoVersion: (previous.videoVersion ?? 0) + 1 }
        : previous);
      setMessage(file ? 'Demo video uploaded.' : 'Demo video removed.');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not update the video.');
    } finally {
      setBusy(false);
    }
  }

  function cancel() {
    setConfirmRemove(false);
    setSelected(undefined);
    onPreview(undefined);
    setMessage('');
  }

  const github = useGithubToken(accessToken);
  return <div className="lf-projects">
    {!selected && (projects.length === 0 ? (
      <div className="lf-empty">
        <Icon name="projects" size={22} />
        <p className="lf-empty-title">No projects added yet.</p>
        <p>Start with the project you are proudest of. Add an image or demo video, or make it live so visitors can run it.</p>
        <button type="button" className="lf-btn lf-btn--primary" onClick={() => open('new')}><Icon name="plus" size={14} />Add project</button>
      </div>
    ) : <>
      <div className="lf-projects-head">
        <p className="lf-projects-count">{projects.length} {projects.length === 1 ? 'project' : 'projects'}</p>
        <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" onClick={() => open('new')}><Icon name="plus" size={14} />Add project</button>
      </div>
      <ul className="lf-project-list">
        {projects.map(item => <ProjectCard key={item.id} project={item} busy={busy}
          onEdit={() => open(item)} onVideo={file => updateVideo(item.id, file)} imageUrl={imageUrls[item.id]}
          githubStatus={github.status} accessToken={accessToken} onGithubChange={github.setStatus}
          image={<ProjectImageRow project={item} accessToken={accessToken} busy={busy}
            onChange={fields => patchProject(item.id, fields)} />} />)}
      </ul>
    </>)}
    <DemoTips open={tipsOpen} onClose={() => setTipsOpen(false)} settings={repoSettings} accessToken={accessToken} />
    {selected && <form ref={formRef} className="lf-project-form" key={project?.id ?? 'new'} onSubmit={submit} onChange={(event) => {
      const data = new FormData(event.currentTarget);
      onPreview({
        ...project, id: project?.id ?? 'unsaved-project', kind,
        name: String(data.get('name') ?? '').trim(),
        description: String(data.get('description') ?? '').trim(),
        repositoryUrl: githubUrl(String(data.get('repository') ?? '')),
      });
    }}>
      <fieldset className="lf-form-fieldset" disabled={busy}>
        <legend className="lf-form-title">{project ? 'Edit project' : 'New project'}</legend>
        <label className="lf-field"><span className="lf-label">Project name</span>
          <input className="lf-input" name="name" required maxLength={120} defaultValue={project?.name} placeholder="What is it called…" autoComplete="off" /></label>
        <label className="lf-field"><span className="lf-label">Description</span>
          <LumiHelper field="project_description" value={descriptionDraft} accessToken={accessToken}
            context={{ projectId: project?.id, hasRepository: Boolean(repositoryDraft.trim()) }}
            onInsert={text => setDescriptionDraft(text)}>
            <textarea className="lf-textarea" name="description" rows={4} maxLength={2000}
              value={descriptionDraft} onChange={event => setDescriptionDraft(event.target.value)}
              placeholder="What does it do, and what was your part in it…" autoComplete="off" />
          </LumiHelper></label>
        <div className="lf-field">
          <label className="lf-label" htmlFor={typeId}>Project type</label>
          <select id={typeId} className="lf-select" value={kind} aria-describedby={`${typeId}-hint`}
            onChange={event => chooseKind(event.target.value === 'live' ? 'live' : 'regular')}>
            <option value="regular" disabled={project?.hasDeployment}>Regular</option>
            <option value="live">Live</option>
          </select>
          <p id={`${typeId}-hint`} className="lf-hint">{kind === 'live'
            ? 'Live projects build from a Dockerfile in a public GitHub repository, so visitors can launch them from your portfolio.'
            : 'Regular projects show a description, a repository link, and media.'}</p>
          {kind === 'live' && <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm lf-tips-open" onClick={() => setTipsOpen(true)}>
            <LumiAvatar size={18} />Demo tips and repo check</button>}
        </div>
        <label className="lf-field"><span className="lf-label">GitHub repository</span>
          <span className="lf-affix"><Icon name="github" />
            <input className="lf-input" name="repository" required={kind === 'live'} autoComplete="off" spellCheck={false}
              pattern={String.raw`\s*((https?://)?(www\.)?github\.com/)?[A-Za-z0-9\-]+/[\w.\-]+/?\s*`}
              title="Enter it as username/repository, like ada/orbit."
              placeholder="username/repository" value={githubPath(repositoryDraft)}
              onChange={event => setRepositoryDraft(githubUrl(event.target.value) ?? '')} /></span></label>
        <label className="lf-field"><span className="lf-label">Live site URL (optional)</span>
          <input className="lf-input" name="siteUrl" type="url" pattern="https://.*" autoComplete="off" spellCheck={false}
            placeholder="https://your-app.vercel.app" defaultValue={project?.siteUrl ?? ''}
            title="Use an https:// link." />
          <span className="lf-hint">Already deployed somewhere? Visitors get a “Visit site” button.</span></label>
        {kind === 'live' && <fieldset className="lf-field lf-demo-login">
          <legend className="lf-label">Demo login (optional)</legend>
          <div className="lf-demo-login-row">
            <input className="lf-input" name="demoUsername" maxLength={120} autoComplete="off" spellCheck={false}
              placeholder="demo@example.com" aria-label="Demo username" defaultValue={project?.demoUsername ?? ''} />
            <input className="lf-input" name="demoPassword" maxLength={120} autoComplete="off" spellCheck={false}
              placeholder="demo-password" aria-label="Demo password" defaultValue={project?.demoPassword ?? ''} />
          </div>
          <span className="lf-hint">Shown to visitors next to Launch. Seed this account in your demo branch, and never use a real password.</span>
        </fieldset>}
        {kind === 'live' && (!project || draftSettingsPending) && <section className="lf-project-draft-settings" aria-label="Environment variables">
          <h3>Environment variables</h3>
          <p className="lf-hint">Add values such as DATABASE_URL, API_KEY, or NODE_ENV. All values are stored in AWS Secrets Manager when you save the project.</p>
          <DraftSettingRows rows={draftEnvironment} onChange={editSettings}
            newId={() => nextSettingId.current++} />
        </section>}
        <div className="lf-field">
          <label className="lf-label" htmlFor="project-demo-video">{kind === 'live' ? 'Fallback demo video (optional)' : 'Demo video (optional)'}</label>
          <input id="project-demo-video" className="lf-input" type="file" accept="video/mp4,video/webm"
            onChange={event => {
              const file = event.target.files?.[0];
              if (!file) return;
              if (!['video/mp4', 'video/webm'].includes(file.type) || file.size === 0 || file.size > maxVideoBytes) {
                event.target.value = '';
                setMessage('Choose an MP4 or WebM file up to 500 MB.');
                return;
              }
              setPendingVideo(file);
              setMessage('');
            }} />
          <p className="lf-hint">{kind === 'live' ? 'Plays on the project’s page while the live demo starts, and when it can’t run. ' : 'Plays on the project’s own page. The portfolio links to it. '}MP4 or WebM, up to 500 MB. {pendingVideo ? `${pendingVideo.name} will upload when you save.` : project?.hasVideo ? 'A demo video is already uploaded.' : ''}</p>
          {project?.hasVideo && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm" onClick={() => {
            setPendingVideo(undefined);
            void updateVideo(project.id);
          }}>
            Remove uploaded video
          </button>}
        </div>
        {kind === 'live' && <fieldset className="lf-build-settings">
          <legend><Icon name="container" />Build settings</legend>
          <div className="lf-build-grid">
            <label className="lf-field"><span className="lf-label">Branch, tag, or commit</span>
              <span className="lf-affix"><Icon name="branch" />
                <input className="lf-input lf-input--code" name="revision" required maxLength={255} placeholder="main" autoComplete="off"
                  spellCheck={false} defaultValue={project?.source?.revision} /></span></label>
            <label className="lf-field"><span className="lf-label">Dockerfile path</span>
              <input className="lf-input lf-input--code" name="dockerfilePath" required maxLength={512} placeholder="Dockerfile" autoComplete="off"
                spellCheck={false} defaultValue={project?.source?.dockerfilePath} /></label>
            <label className="lf-field"><span className="lf-label">Container port</span>
              <input className="lf-input lf-input--code" name="containerPort" type="number" inputMode="numeric" min={1} max={65535} required autoComplete="off"
                placeholder="8000" defaultValue={project?.source?.containerPort} /></label>
            <label className="lf-field"><span className="lf-label">Health check path</span>
              <input className="lf-input lf-input--code" name="healthCheckPath" required maxLength={256} placeholder="/health" autoComplete="off"
                spellCheck={false} defaultValue={project?.source?.healthCheckPath} /></label>
          </div>
          <p className="lf-hint">Environment variables are optional. Save the project before deploying.</p>
        </fieldset>}
        <div className="lf-form-actions">
          <button className="lf-btn lf-btn--primary" aria-busy={busy}>Save project</button>
          <button type="button" className="lf-btn lf-btn--secondary" onClick={cancel}>Cancel</button>
          {project && (confirmRemove ? <span className="lf-confirm lf-form-remove" role="group" aria-label="Confirm removal">
            <button type="button" className="lf-btn lf-btn--danger-solid" onClick={() => save('DELETE')}>Remove for good</button>
            <button type="button" className="lf-btn lf-btn--ghost" onClick={() => setConfirmRemove(false)}>Keep</button>
          </span> : <button type="button" className="lf-btn lf-btn--danger lf-form-remove" onClick={() => setConfirmRemove(true)}>
            <Icon name="trash" size={14} />Remove project</button>)}
        </div>
      </fieldset>
    </form>}
    {selected && project && kind === 'live' && accessToken && !draftSettingsPending && <div className="lf-project-settings" key={settingsVersion}>
      <ProjectEnvironment id={project.id} token={accessToken} />
    </div>}
    <div className="lf-sync"><p role="status" className="lf-sync-line">{message}</p></div>
  </div>;
}

function DraftSettingRows({ rows, onChange, newId }: {
  rows: SettingRow[];
  onChange: (rows: SettingRow[]) => void;
  newId: () => number;
}) {
  const label = 'environment variable';
  return <div className="lf-draft-setting-group">
    {rows.length > 0 && <ul className="lf-vars-list">
      {rows.map((row, index) => <li key={row.id}>
        <fieldset className="lf-var-row">
          <legend className="lf-visually-hidden">Environment variable {index + 1}</legend>
          <label className="lf-field"><span className="lf-label">Name</span>
            <input className="lf-input lf-input--code" required pattern="[A-Z_][A-Z0-9_]*" maxLength={128}
              placeholder="DATABASE_URL" autoComplete="off" spellCheck={false}
              value={row.name} onChange={event => onChange(rows.map(item => item.id === row.id ? { ...item, name: event.target.value } : item))} /></label>
          <label className="lf-field"><span className="lf-label">Value</span>
            <input className="lf-input lf-input--code" required type="password" autoComplete="new-password" maxLength={4096} spellCheck={false}
              value={row.value} onChange={event => onChange(rows.map(item => item.id === row.id ? { ...item, value: event.target.value } : item))} /></label>
          <button type="button" className="lf-icon-btn" data-tone="danger" aria-label={`Remove ${label} ${row.name || index + 1}`}
            onClick={() => onChange(rows.filter(item => item.id !== row.id))}><Icon name="close" /></button>
        </fieldset>
      </li>)}
    </ul>}
    <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={rows.length >= 100}
      onClick={() => onChange([...rows, { id: newId(), name: '', value: '' }])}>
      <Icon name="plus" size={14} />Add {label}
    </button>
  </div>;
}

const coverTones = ['plum', 'rose', 'mint', 'sky', 'sand'] as const;

function coverTone(name = '') {
  let hash = 0;
  for (const character of name) hash = (hash * 31 + character.charCodeAt(0)) | 0;
  return coverTones[Math.abs(hash) % coverTones.length];
}

// Owners type username/repository; the project stores the full GitHub link.
// A pasted github.com link also works.
function githubPath(value?: string | null) {
  return (value ?? '').trim().replace(/^(https?:\/\/)?(www\.)?github\.com\//i, '').replace(/\/+$/, '');
}

function githubUrl(value: string) {
  const path = githubPath(value);
  return path ? 'https://github.com/' + path : '';
}

function repositoryLabel(value?: string | null) {
  try {
    const url = new URL(value ?? '');
    return url.hostname.replace(/^www\./, '') + url.pathname.replace(/\/$/, '');
  } catch {
    return '';
  }
}

function ProjectCard({ project, busy, onEdit, onVideo, image, imageUrl, githubStatus, accessToken, onGithubChange }: {
  project: Project;
  busy: boolean;
  onEdit: () => void;
  onVideo: (file?: File) => void;
  image: React.ReactNode;
  imageUrl?: string;
  githubStatus: ReturnType<typeof useGithubToken>['status'];
  accessToken?: string;
  onGithubChange: (status: { connected: boolean; login: string | null }) => void;
}) {
  const name = project.name || 'Untitled project';
  const live = project.kind === 'live';
  const repo = repositoryLabel(project.repositoryUrl);
  return <li className="lf-project-card" data-kind={project.kind}>
    <div className="lf-project-main">
      <div className="lf-project-cover" data-tone={coverTone(project.name)}>
        {imageUrl ? <img className="lf-project-cover-image" src={imageUrl} alt="" />
          : <span className="lf-project-monogram" aria-hidden="true">{name.trim().charAt(0).toUpperCase()}</span>}
        {project.hasVideo && <span className="lf-project-cover-badge" aria-hidden="true"><Icon name="play" size={10} /></span>}
      </div>
      <div className="lf-project-body">
        <div className="lf-project-title-row">
          <h3 className="lf-project-name">{name}</h3>
          {live && <span className="lf-badge" data-tone="signal">Live</span>}
        </div>
        {project.description && <p className="lf-project-desc">{project.description}</p>}
        {repo && <p className="lf-project-repo"><Icon name="github" size={14} /><span className="lf-code" translate="no">{repo}</span></p>}
      </div>
      <button type="button" className="lf-icon-btn lf-project-edit" disabled={busy} onClick={onEdit} title="Edit project"
        aria-label={`Edit ${project.name || 'untitled project'}`}><Icon name="edit" /></button>
    </div>
    {image}
    <div className="lf-project-media">
      <span className="lf-project-media-label"><Icon name="video" size={15} />{live
        ? project.hasVideo ? 'Fallback video added' : 'No fallback video yet'
        : project.hasVideo ? 'Demo video added' : 'No demo video yet'}</span>
      <span className="lf-project-media-actions">
        <label className="lf-btn lf-btn--ghost lf-btn--sm lf-file">
          <Icon name="upload" size={14} />{project.hasVideo ? 'Replace video' : 'Upload video'}
          <input type="file" accept="video/mp4,video/webm" disabled={busy}
            aria-label={`Upload ${live ? 'fallback' : 'demo'} video for ${project.name || 'untitled project'}`}
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = '';
              if (file) onVideo(file);
            }} />
        </label>
        {project.hasVideo && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm" disabled={busy}
          onClick={() => onVideo()}>Remove video</button>}
      </span>
      <small className="lf-hint">{live ? 'Shown on the project’s page when the live demo can’t run. ' : ''}MP4 or WebM. Up to 500 MB.</small>
      {live && <AiDemoVideo project={project} accessToken={accessToken} onAccepted={() => {}} />}
    </div>
    {live && <div className="lf-project-live">
      <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={onEdit}>
        <Icon name="plus" size={14} />Edit environment variables
      </button>
      <GithubConnectButton status={githubStatus} accessToken={accessToken} onChange={onGithubChange} />
      <StartExplainer projectId={project.id} accessToken={accessToken} />
    </div>}
  </li>;
}

// The project's photo: its own row with its own buttons. On upload the server suggests
// alt text (Nova Lite) that the owner can edit; on the portfolio the photo fills the
// project's image slot and a demo video moves behind a "Watch demo" button.
function ProjectImageRow({ project, accessToken, busy, onChange }: {
  project: Project; accessToken?: string; busy: boolean; onChange: (fields: Partial<Project>) => void;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [alt, setAlt] = useState(project.imageAlt ?? '');
  useEffect(() => setAlt(project.imageAlt ?? ''), [project.imageAlt]);
  const url = `${path}/${project.id}/image`;
  const auth = { Authorization: `Bearer ${accessToken}` };
  const name = project.name || 'untitled project';

  async function update(file?: File) {
    const invalid = file ? portraitError(file) : '';
    setError(invalid);
    if (invalid || !accessToken) return;
    setSaving(true);
    try {
      const response = await fetch(url, { method: file ? 'PUT' : 'DELETE', headers: { ...auth, ...(file && { 'Content-Type': file.type }) }, body: file });
      if (!response.ok) throw new Error(response.status === 422 ? 'Choose a valid still image up to 16 megapixels.'
        : response.status === 503 ? 'Image storage is unavailable. Try again later.' : 'Could not update the image. Try again.');
      if (!file) return onChange({ hasImage: false, imageAlt: undefined });
      const listed: Project[] = await fetch(path, { headers: auth, cache: 'no-store' }).then(r => r.ok ? r.json() : []).catch(() => []);
      onChange({ hasImage: true, imageVersion: (project.imageVersion ?? 0) + 1,
        imageAlt: listed.find(item => item.id === project.id)?.imageAlt });
    } catch (problem) {
      setError(problem instanceof Error && problem.message ? problem.message : 'Could not update the image. Try again.');
    } finally {
      setSaving(false);
    }
  }

  async function saveAlt() {
    const text = alt.trim();
    if (text === (project.imageAlt ?? '')) return;
    const response = await fetch(`${url}/alt`, { method: 'PUT', headers: { ...auth, 'Content-Type': 'application/json' }, body: JSON.stringify({ alt: text }) })
      .catch(() => null);
    if (response?.ok) { setError(''); onChange({ imageAlt: text || undefined }); }
    else setError('Could not save the image description. Try again.');
  }

  return <div className="lf-project-media">
    <span className="lf-project-media-label"><Icon name="image" size={15} />{project.hasImage ? 'Image added' : 'No image yet'}</span>
    <span className="lf-project-media-actions">
      <label className="lf-btn lf-btn--ghost lf-btn--sm lf-file">
        <Icon name="upload" size={14} />{project.hasImage ? 'Replace image' : 'Upload image'}
        <input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy || saving} aria-label={`Upload image for ${name}`}
          onChange={event => {
            const file = event.target.files?.[0];
            event.target.value = '';
            if (file) void update(file);
          }} />
      </label>
      {project.hasImage && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm" disabled={busy || saving}
        onClick={() => void update()}>Remove image</button>}
    </span>
    <small className="lf-hint" role="status">{saving ? 'Uploading and describing the image…' : 'JPEG, PNG, or WebP. Up to 5 MiB. Shown as the project’s picture.'}</small>
    {project.hasImage && <label className="lf-project-alt">
      <span className="lf-label">Image description (alt text)</span>
      <input className="lf-input" value={alt} maxLength={250} placeholder="Describe what the image shows"
        onChange={event => setAlt(event.target.value)} onBlur={() => void saveAlt()} />
      <small className="lf-hint">Suggested by AI for people using screen readers. Edit it if it isn’t right.</small>
    </label>}
    {error && <p className="lf-error" role="alert"><Icon name="alert" />{error}</p>}
  </div>;
}

// "Demo didn't start?" Lumi reads the project's recent startup output and says why, with a fix.
function StartExplainer({ projectId, accessToken }: { projectId: string; accessToken?: string }) {
  const [state, setState] = useState<'idle' | 'busy' | 'done'>('idle');
  const [text, setText] = useState('');
  async function ask() {
    if (!accessToken) return;
    setState('busy');
    try {
      const response = await fetch(`${path}/${projectId}/explain-start`, {
        method: 'POST', headers: { Authorization: `Bearer ${accessToken}` },
      });
      const body = response.ok ? await response.json() : null;
      setText(body?.explanation
        || (body?.reason === 'no_logs'
          ? 'Lumi found no startup output in the last hour. Launch the demo from your portfolio once, then ask again.'
          : 'Lumi couldn’t work it out right now. Try again in a minute.'));
    } catch {
      setText('Couldn’t reach Lumi. Try again.');
    } finally { setState('done'); }
  }
  return <div className="lf-start-explainer">
    <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" disabled={state === 'busy'} onClick={() => void ask()}>
      <LumiAvatar size={18} />{state === 'busy' ? 'Lumi is reading the logs…' : 'Demo didn’t start? Ask Lumi why'}</button>
    {state === 'done' && <p className="lf-start-explainer-text" role="status">{text}</p>}
  </div>;
}

export function DraftProjectMedia({ project, accessToken }: { project: Project; accessToken?: string }) {
  return project.hasVideo ? <ProjectVideo key={project.videoVersion ?? 0} id={project.id} accessToken={accessToken} /> : null;
}

function ProjectVideo({ id, accessToken }: { id: string; accessToken?: string }) {
  const [url, setUrl] = useState('');
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(false);
  const request = useRef<AbortController | null>(null);
  const objectUrl = useRef('');
  useEffect(() => () => {
    request.current?.abort();
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
  }, []);

  async function play() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setMessage('');
    try {
      const response = await fetch(`${path}/${id}/video`, {
        headers: { Authorization: `Bearer ${accessToken}` },
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!response.ok) throw new Error();
      if (response.headers.get('Content-Type')?.includes('application/json')) {
        const result = await response.json();
        setUrl(result.url);
      } else {
        objectUrl.current = URL.createObjectURL(await response.blob());
        setUrl(objectUrl.current);
      }
    } catch {
      if (!controller.signal.aborted) setMessage('Could not load the demo video.');
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  return <div className="project-video-preview">
    {url ? <video src={url} controls playsInline preload="metadata" aria-label="Project demo video"
      onError={() => {
        if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
        objectUrl.current = '';
        setUrl('');
        setMessage('Could not play the demo video.');
      }} /> : <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={loading} onClick={play}>{loading ? 'Loading video…' : 'Watch demo video'}</button>}
    {message && <p role="status">{message}</p>}
  </div>;
}
