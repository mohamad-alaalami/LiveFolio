import { ProjectDiagnostics } from './ProjectDiagnostics';
import { ProjectVariables } from './ProjectVariables';
import React, { useEffect, useRef, useState } from 'react';
import { ImageUpload, useImageAsset } from './ImageAsset';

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

  return { projects, error, change, changeVideo, updateImageFlag, retry: () => { setError(false); setAttempt(value => value + 1); } };
}

export function ProjectsEditor({ projects, change, changeVideo, accessToken, updateImageFlag, onPreview }: {
  projects: Project[];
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
  const project = selected === 'new' ? undefined : selected;

  function open(next: Project | 'new') {
    setMessage('');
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

  return <div className="projects-editor">
    {projects.length === 0 && <p>No projects added yet.</p>}
    <ul className="project-editor-list">
      {projects.map(item => <li key={item.id}>
        <span>{item.name || 'Untitled project'} · {item.kind === 'live' ? 'Live' : 'Regular'}</span>
        <button type="button" disabled={busy} onClick={() => open(item)} aria-label={`Edit ${item.name || 'untitled project'}`}>Edit</button>
        {!selected && item.kind === 'live' && accessToken &&
          <>
            <p className="project-deployment-note">Built automatically when you publish, only if its settings changed.</p>
            <ProjectDiagnostics id={item.id} token={accessToken} />
            <details className="project-deployment">
              <summary>Configure variables</summary>
              <ProjectVariables id={item.id} token={accessToken} />
            </details>
          </>}
        <label className="project-video-upload">
          {item.hasVideo ? 'Replace demo video' : 'Upload demo video'}
          <input type="file" accept="video/mp4,video/webm" disabled={busy}
            aria-label={`Upload demo video for ${item.name || 'untitled project'}`}
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = '';
              if (file) void updateVideo(item.id, file);
            }} />
          <small>MP4 or WebM. Up to 500 MB.</small>
        </label>
        {item.hasVideo && <button type="button" disabled={busy}
          onClick={() => updateVideo(item.id)}>Remove video</button>}
      </li>)}
    </ul>
    {!selected && <button type="button" className="button button-outline" onClick={() => open('new')}>Add project</button>}
    {selected && <form key={project?.id ?? 'new'} onSubmit={submit} onChange={(event) => {
      const data = new FormData(event.currentTarget);
      onPreview({
        ...project, id: project?.id ?? 'unsaved-project', kind,
        name: String(data.get('name') ?? '').trim(),
        description: String(data.get('description') ?? '').trim(),
        repositoryUrl: String(data.get('repositoryUrl') ?? '').trim(),
      });
    }}>
      <fieldset className="record-controls" disabled={busy}>
        <legend>{project ? 'Edit project' : 'New project'}</legend>
        <label>Project name<input name="name" required maxLength={120} defaultValue={project?.name} /></label>
        <label>Description<textarea name="description" maxLength={2000} defaultValue={project?.description} /></label>
        <label>Project type
          <select value={kind} onChange={event => setKind(event.target.value === 'live' ? 'live' : 'regular')}>
            <option value="regular" disabled={project?.hasDeployment}>Regular</option>
            <option value="live">Live</option>
          </select>
        </label>
        <label>GitHub repository URL<input name="repositoryUrl" type="url" required={kind === 'live'} defaultValue={project?.repositoryUrl ?? ''} /></label>
        {project && <ProjectImageUpload project={project} accessToken={accessToken} updateImageFlag={updateImageFlag} />}
        {kind === 'live' && <>
          <label>Branch, tag, or commit<input name="revision" required maxLength={255} defaultValue={project?.source?.revision} /></label>
          <label>Dockerfile path<input name="dockerfilePath" required maxLength={512} placeholder="Dockerfile" defaultValue={project?.source?.dockerfilePath} /></label>
          <label>Container port<input name="containerPort" type="number" min={1} max={65535} required defaultValue={project?.source?.containerPort} /></label>
          <label>Health check path<input name="healthCheckPath" required maxLength={256} placeholder="/health" defaultValue={project?.source?.healthCheckPath} /></label>
          <p>Save these settings before deploying from the project list.</p>
        </>}
        <div className="record-actions">
          <button className="button button-primary">Save project</button>
          <button type="button" className="button button-outline" onClick={() => { setSelected(undefined); onPreview(undefined); setMessage(''); }}>Cancel</button>
          {project && <button type="button" className="button button-outline" onClick={() => save('DELETE')}>Remove project</button>}
        </div>
      </fieldset>
    </form>}
    {message && <p role="status">{message}</p>}
  </div>;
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
      }} /> : <button type="button" disabled={loading} onClick={play}>{loading ? 'Loading video…' : 'Watch demo video'}</button>}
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
