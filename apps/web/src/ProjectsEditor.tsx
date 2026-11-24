import { ProjectVariables } from './ProjectVariables';
import { ProjectDiagnostics } from './ProjectDiagnostics';
import React, { useEffect, useId, useRef, useState } from 'react';
import { ImageUpload, useImageAsset } from './ImageAsset';
import { Icon } from './ui/Icon';

export type Project = {
  id: string;
  name?: string;
  description?: string;
  kind: 'regular' | 'live';
  repositoryUrl?: string | null;
  screenshotUrl?: string | null;
  hasVideo?: boolean;
  hasImage?: boolean;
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

export function useProjects(accessToken?: string) {
  const [projects, setProjects] = useState<Project[]>();
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!accessToken) return;
    const controller = new AbortController();
    fetch(path, {
      headers: { Authorization: `Bearer ${accessToken}` },
      signal: controller.signal,
      cache: 'no-store',
    }).then(async response => {
      if (!response.ok) throw new Error();
      setProjects(await response.json());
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
    if (!response.ok) return response.status;
    if (method === 'DELETE') {
      setProjects(previous => previous?.filter(project => project.id !== id));
    } else {
      const saved: Project = await response.json();
      setProjects(previous => id
        ? previous?.map(project => project.id === id ? saved : project)
        : [...(previous ?? []), saved]);
    }
    return response.status;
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

  function updateImageFlag(id: string, hasImage: boolean) {
    setProjects(previous => previous?.map(project => project.id === id
      ? { ...project, hasImage, imageVersion: (project.imageVersion ?? 0) + 1 } : project));
  }

  function markDeployed(id: string) {
    setProjects(previous => previous?.some(project => project.id === id && !project.hasDeployment)
      ? previous.map(project => project.id === id ? { ...project, hasDeployment: true } : project)
      : previous);
  }

  return { projects, error, change, changeVideo, updateImageFlag, markDeployed, retry: () => { setError(false); setAttempt(value => value + 1); } };
}

export function ProjectsEditor({ projects, change, changeVideo, accessToken, updateImageFlag, onPreview, markDeployed }: {
  projects: Project[];
  markDeployed?: (id: string) => void;
  onPreview: (project: Project | undefined) => void;
  change: ReturnType<typeof useProjects>['change'];
  changeVideo: ReturnType<typeof useProjects>['changeVideo'];
  accessToken?: string;
  updateImageFlag: ReturnType<typeof useProjects>['updateImageFlag'];
}) {
  const [selected, setSelected] = useState<Project | 'new'>();
  const [kind, setKind] = useState<Project['kind']>('regular');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const project = selected === 'new' ? undefined : selected;
  const typeId = useId();

  function open(next: Project | 'new') {
    setMessage('');
    setConfirmRemove(false);
    setKind(next === 'new' ? 'regular' : next.kind);
    setSelected(next);
    onPreview(undefined);
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = (key: string) => String(data.get(key) ?? '').trim();
    const body = {
      name: value('name'), description: value('description'), kind,
      repositoryUrl: value('repositoryUrl') || null,
      screenshotUrl: project?.screenshotUrl ?? null,
      source: kind === 'live' ? {
        revision: value('revision'), dockerfilePath: value('dockerfilePath'),
        containerPort: Number(value('containerPort')), healthCheckPath: value('healthCheckPath'),
      } : null,
    };
    if (!body.name || (kind === 'live' && (!body.source?.revision || !body.source.dockerfilePath))) {
      setMessage('Enter a project name and complete the required live project fields.');
      return;
    }
    await save(project ? 'PUT' : 'POST', body);
  }

  async function save(method: 'POST' | 'PUT' | 'DELETE', body?: object) {
    if (busy) return;
    setBusy(true);
    setMessage('');
    try {
      const status = await change(method, project?.id, body);
      if (status >= 200 && status < 300) {
        setSelected(undefined);
        onPreview(undefined);
        setMessage(method === 'DELETE' ? 'Project removed from your draft.' : 'Project saved. You can upload a demo video from the project list.');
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

  async function updateVideo(id: string, file?: File) {
    setMessage('');
    if (file && (!['video/mp4', 'video/webm'].includes(file.type) || file.size === 0 || file.size > maxVideoBytes)) {
      setMessage('Choose an MP4 or WebM file up to 500 MB.');
      return;
    }
    setBusy(true);
    try {
      await changeVideo(id, file);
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
        {projects.map(item => <ProjectCard key={item.id} project={item} busy={busy} accessToken={accessToken}
          onEdit={() => open(item)} onVideo={file => updateVideo(item.id, file)}
          onDeployed={() => markDeployed?.(item.id)} />)}
      </ul>
    </>)}
    {selected && <form className="lf-project-form" key={project?.id ?? 'new'} onSubmit={submit} onChange={(event) => {
      const data = new FormData(event.currentTarget);
      onPreview({
        ...project, id: project?.id ?? 'unsaved-project', kind,
        name: String(data.get('name') ?? '').trim(),
        description: String(data.get('description') ?? '').trim(),
        repositoryUrl: String(data.get('repositoryUrl') ?? '').trim(),
      });
    }}>
      <fieldset className="lf-form-fieldset" disabled={busy}>
        <legend className="lf-form-title">{project ? 'Edit project' : 'New project'}</legend>
        <label className="lf-field"><span className="lf-label">Project name</span>
          <input className="lf-input" name="name" required maxLength={120} defaultValue={project?.name} placeholder="What is it called…" autoComplete="off" /></label>
        <label className="lf-field"><span className="lf-label">Description</span>
          <textarea className="lf-textarea" name="description" rows={4} maxLength={2000} defaultValue={project?.description}
            placeholder="What does it do, and what was your part in it…" autoComplete="off" /></label>
        <div className="lf-field">
          <label className="lf-label" htmlFor={typeId}>Project type</label>
          <select id={typeId} className="lf-select" value={kind} aria-describedby={`${typeId}-hint`}
            onChange={event => setKind(event.target.value === 'live' ? 'live' : 'regular')}>
            <option value="regular" disabled={project?.hasDeployment}>Regular</option>
            <option value="live">Live</option>
          </select>
          <p id={`${typeId}-hint`} className="lf-hint">{kind === 'live'
            ? 'Live projects build from a Dockerfile in a public GitHub repository, so visitors can launch them from your portfolio.'
            : 'Regular projects show a description, a repository link, and media.'}</p>
        </div>
        <label className="lf-field"><span className="lf-label">GitHub repository URL</span>
          <span className="lf-affix"><Icon name="github" />
            <input className="lf-input" name="repositoryUrl" type="url" required={kind === 'live'} autoComplete="off" spellCheck={false}
              placeholder="https://github.com/you/project" defaultValue={project?.repositoryUrl ?? ''} /></span></label>
        {project
          ? <div className="lf-field"><span className="lf-label">Project image</span>
            <ProjectImageUpload project={project} accessToken={accessToken} updateImageFlag={updateImageFlag} /></div>
          : <p className="lf-hint lf-field">You can add an image after you save the project.</p>}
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
          <p className="lf-hint">Save the project, configure any environment variables, then publish your portfolio.</p>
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
    <div className="lf-sync"><p role="status" className="lf-sync-line">{message}</p></div>
  </div>;
}

const coverTones = ['plum', 'rose', 'mint', 'sky', 'sand'] as const;

function coverTone(name = '') {
  let hash = 0;
  for (const character of name) hash = (hash * 31 + character.charCodeAt(0)) | 0;
  return coverTones[Math.abs(hash) % coverTones.length];
}

function repositoryLabel(value?: string | null) {
  try {
    const url = new URL(value ?? '');
    return url.hostname.replace(/^www\./, '') + url.pathname.replace(/\/$/, '');
  } catch {
    return '';
  }
}

function ProjectCard({ project, busy, accessToken, onEdit, onVideo, onDeployed }: {
  project: Project;
  busy: boolean;
  accessToken?: string;
  onEdit: () => void;
  onVideo: (file?: File) => void;
  onDeployed: () => void;
}) {
  const name = project.name || 'Untitled project';
  const live = project.kind === 'live';
  const repo = repositoryLabel(project.repositoryUrl);
  return <li className="lf-project-card" data-kind={project.kind}>
    <div className="lf-project-main">
      <div className="lf-project-cover" data-tone={coverTone(project.name)}>
        {project.hasImage
          ? <ProjectThumb key={project.imageVersion ?? 0} project={project} accessToken={accessToken} />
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
    <div className="lf-project-media">
      <span className="lf-project-media-label"><Icon name="video" size={15} />{project.hasVideo ? 'Demo video added' : 'No demo video yet'}</span>
      <span className="lf-project-media-actions">
        <label className="lf-btn lf-btn--ghost lf-btn--sm lf-file">
          <Icon name="upload" size={14} />{project.hasVideo ? 'Replace demo video' : 'Upload demo video'}
          <input type="file" accept="video/mp4,video/webm" disabled={busy}
            aria-label={`Upload demo video for ${project.name || 'untitled project'}`}
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = '';
              if (file) onVideo(file);
            }} />
        </label>
        {project.hasVideo && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm" disabled={busy}
          onClick={() => onVideo()}>Remove video</button>}
      </span>
      <small className="lf-hint">MP4 or WebM. Up to 500 MB.</small>
    </div>
    {live && accessToken && <div className="lf-project-live">
      <p className="lf-hint">Built automatically when you publish, only if its settings changed.</p>
      <ProjectDiagnostics id={project.id} token={accessToken} />
      <details className="lf-disclosure lf-vars-disclosure">
        <summary><Icon name="right" className="lf-chevron" />Configure variables</summary>
        <ProjectVariables id={project.id} token={accessToken} />
      </details>
    </div>}
  </li>;
}

function ProjectThumb({ project, accessToken }: { project: Project; accessToken?: string }) {
  const asset = useImageAsset(`${path}/${project.id}/image`, accessToken);
  return asset.url ? <img src={asset.url} alt="" width={104} height={78} />
    : asset.error ? <span className="lf-project-monogram" aria-hidden="true">{(project.name || 'U').trim().charAt(0).toUpperCase()}</span>
      : <span className="lf-skeleton lf-project-cover-loading" />;
}

export function DraftProjectMedia({ project, accessToken }: { project: Project; accessToken?: string }) {
  return <>
    {project.hasImage && <ProjectImage key={project.imageVersion ?? 0} project={project} accessToken={accessToken} />}
    {project.hasVideo && <ProjectVideo key={project.videoVersion ?? 0} id={project.id} accessToken={accessToken} />}
  </>;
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

function ProjectImageUpload({ project, accessToken, updateImageFlag }: {
  project: Project; accessToken?: string; updateImageFlag: ReturnType<typeof useProjects>['updateImageFlag'];
}) {
  const asset = useImageAsset(`${path}/${project.id}/image`, accessToken, Boolean(project.hasImage));
  return <ImageUpload label="Upload project image" asset={{
    ...asset,
    update: async (file) => {
      if (!accessToken) return;
      await asset.update(file, () => updateImageFlag(project.id, Boolean(file)));
    },
  }} />;
}

function ProjectImage({ project, accessToken }: { project: Project; accessToken?: string }) {
  const asset = useImageAsset(`${path}/${project.id}/image`, accessToken);
  return asset.url ? <img className="project-preview-image" src={asset.url}
    alt={`Screenshot of ${project.name || 'project'}`} /> :
    asset.error ? <p role="status">{asset.error}</p> : null;
}
