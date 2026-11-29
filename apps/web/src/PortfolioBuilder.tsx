import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { RecordEditor, recordLabels, useRecords, type RecordSection, type Entry, type Records } from './RecordSections';
import { ProjectsEditor, DraftProjectMedia, useProjectImages, useProjects, type Project } from './ProjectsEditor';
import { PublicationControls, publicProjectUrl } from './Publication';
import { PortfolioTemplate } from './PortfolioTemplate';
import { DemoNotice, ProjectPageFrame } from './ProjectPage';
import { projectSlugs } from './projectRoutes';
import { templateChoices, templateId, type TemplateId } from './templates';
import { templateSample } from './templateSample';
import { useImageAsset } from './ImageAsset';
import { useDraftAutosave } from './useDraftAutosave';
import { usePersonalDraft } from './usePersonalDraft';
import { fieldError, personalFields } from './personalFields.js';
import { Icon } from './ui/Icon';
import { sectionFromSearch, sectionGroups, sectionMeta, studioHeaderSlotId, type Section } from './studio/sections';
import { portfolioGuide } from './studio/guide';
import { StudioGuide } from './studio/StudioGuide';
import { PreviewCanvas, contentRevision } from './studio/PreviewCanvas';
import { PersonalSection } from './studio/PersonalSection';
import { LumiGreeting } from './Lumi';
import { ChatbotSection } from './ChatbotSection';

const editablePersonalFields = Object.values(personalFields).flat();
const minEditorWidth = 260;
const minPreviewWidth = 320;
const dividerWidth = 8;
const defaultEditorWidth = 320;
const editorWidthKey = 'livefolio:studio-editor-width:v1';
// Dragging the divider this far past the minimum width hides the editor panel.
const collapseDistance = 120;

function savedEditorWidth() {
  try {
    const value = Number(window.localStorage.getItem(editorWidthKey));
    return Number.isFinite(value) && value >= minEditorWidth ? value : defaultEditorWidth;
  } catch {
    return defaultEditorWidth;  // Storage blocked: use the default.
  }
}

function rememberEditorWidth(width: number) {
  try { window.localStorage.setItem(editorWidthKey, String(Math.round(width))); } catch { /* not essential */ }
}

export function PortfolioBuilder({ subdomain, accessToken }: { subdomain: string; accessToken?: string }) {
  const [section, setSection] = useState<Section>(() =>
    typeof window === 'undefined' ? 'Template' : sectionFromSearch(window.location.search));
  const [view, setView] = useState<'edit' | 'preview'>('edit');
  const [showExample, setShowExample] = useState(false);
  const [editorHidden, setEditorHidden] = useState(false);
  const [editorWidth, setEditorWidth] = useState(() => typeof window === 'undefined' ? defaultEditorWidth : savedEditorWidth());
  const [headerSlot, setHeaderSlot] = useState<HTMLElement | null>(null);
  const workspaceRef = useRef<HTMLDivElement>(null);
  const draggingDivider = useRef(false);
  // Before paint, so the fallback bar never flashes when the app header has a slot.
  useLayoutEffect(() => setHeaderSlot(document.getElementById(studioHeaderSlotId)), []);
  const { records, error: recordsError, retry, save } = useRecords(accessToken);
  // Record editors keep their own rows, so after a resume import they are rebuilt from the
  // freshly loaded records (otherwise a later edit would save the old rows over the import).
  const [recordsEpoch, setRecordsEpoch] = useState(0);
  const awaitingImport = useRef(false);
  useEffect(() => {
    if (awaitingImport.current && records) { awaitingImport.current = false; setRecordsEpoch(value => value + 1); }
  }, [records]);
  const recordSection = section === 'Education' || section === 'Experience' || section === 'Skills'
    ? recordLabels[section] : null;
  const { projects, error: projectsError, change, changeVideo, patchProject, retry: retryProjects } = useProjects(accessToken);
  const projectImages = useProjectImages(projects, accessToken);
  const personal = usePersonalDraft(accessToken);
  const { fields, draft } = personal;
  const invalidPersonalFields = editablePersonalFields.some(field => fieldError(field, fields[field.key] ?? ''));
  const autosave = useDraftAutosave(personal.pending, personal.save);
  const portrait = useImageAsset('/api/portfolio/portrait', accessToken);
  const personalSection = section === 'Profile' || section === 'About' || section === 'Links' ? section : null;

  const [recordEdits, setRecordEdits] = useState<Partial<Records>>({});
  const [projectEdit, setProjectEdit] = useState<Project>();
  const displayedRecords = { ...records, ...recordEdits };
  const displayedProjects = projectEdit
    ? [...(projects ?? []).map(project => project.id === projectEdit.id ? projectEdit : project),
        ...(projectEdit.id === 'unsaved-project' ? [projectEdit] : [])]
    : projects;
  const previewContent = {
    ...draft, ...displayedRecords,
    projects: displayedProjects?.map(({ id, name, description, repositoryUrl, screenshotUrl, hasImage, imageAlt, kind, hasVideo }) => ({
      id, name, description, repositoryUrl, kind, imageAlt, hasVideo, screenshotUrl: hasImage ? projectImages[id] : screenshotUrl,
    })),
  };
  const hasPreviewContent = Boolean(
    Object.entries(draft).some(([key, value]) => key !== 'template' && Boolean(value)) || portrait.url || displayedProjects?.some(project => project.name?.trim())
    || Object.values(displayedRecords).some(entries => entries.some(entry => entry.name.trim()))
  );
  const exampleActive = section === 'Template' && showExample;
  const selectedTemplate = templateId(draft.template);
  const displayedContent = exampleActive ? { ...templateSample, template: selectedTemplate } : previewContent;
  const unsaved = Boolean(personal.pending) || Object.keys(recordEdits).length > 0 || Boolean(projectEdit);
  // Clicking "View live demo" or "Watch demo video" in the preview shows that project's page, as visitors see it.
  const [previewProjectId, setPreviewProjectId] = useState<string>();
  const previewSlugs = projectSlugs(previewContent.projects);
  const previewProject = exampleActive ? undefined
    : displayedProjects?.find(project => project.id === previewProjectId && previewSlugs.has(project.id));

  const guide = portfolioGuide({
    draft, hasPortrait: Boolean(portrait.url), skills: displayedRecords.skills, projects: displayedProjects,
  });
  const counts: Partial<Record<Section, number>> = {
    Projects: displayedProjects?.filter(project => project.name?.trim()).length,
    Skills: displayedRecords.skills?.filter(entry => entry.name.trim()).length,
    Experience: displayedRecords.experience?.filter(entry => entry.name.trim()).length,
    Education: displayedRecords.education?.filter(entry => entry.name.trim()).length,
  };

  function previewRecords(section: RecordSection, entries: Entry[]) {
    setRecordEdits(previous => ({ ...previous, [section]: entries }));
  }

  async function saveRecords(section: RecordSection, entries: Entry[]) {
    await save(section, entries);
    setRecordEdits(previous => {
      if (previous[section] !== entries) return previous;
      const next = { ...previous };
      delete next[section];
      return next;
    });
  }

  function navigate(next: Section) {
    if (next !== 'Template') setShowExample(false);
    setSection(next);
    setView('edit');
    const url = new URL(window.location.href);
    url.searchParams.set('section', next.toLowerCase());
    window.history.replaceState(window.history.state, '', url);
  }

  function toggleExample() {
    const next = !showExample;
    setShowExample(next);
    if (next && window.matchMedia('(max-width: 699px)').matches) setView('preview');
  }

  function editorWidthLimit() {
    const availableWidth = workspaceRef.current?.clientWidth ?? (typeof window === 'undefined' ? 1200 : window.innerWidth);
    return Math.max(minEditorWidth, availableWidth - minPreviewWidth - dividerWidth);
  }

  function resizeEditor(width: number, remember = false) {
    const next = Math.min(editorWidthLimit(), Math.max(minEditorWidth, width));
    setEditorWidth(next);
    if (remember) rememberEditorWidth(next);
  }

  function startResize(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    draggingDivider.current = true;
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function moveResize(event: React.PointerEvent<HTMLDivElement>) {
    if (!draggingDivider.current || !workspaceRef.current) return;
    const width = event.clientX - workspaceRef.current.getBoundingClientRect().left;
    // Pushed well past the minimum: the panel snaps shut. Dragging back out reopens it.
    if (width < minEditorWidth - collapseDistance) { setEditorHidden(true); return; }
    setEditorHidden(false);
    resizeEditor(width);
  }

  // Pressing the section that is already open hides the editor panel; any section reopens it.
  function pressSection(item: Section) {
    if (item === section && !editorHidden && window.matchMedia('(min-width: 900px)').matches) {
      setEditorHidden(true);
      return;
    }
    setEditorHidden(false);
    navigate(item);
  }

  function stopResize(event: React.PointerEvent<HTMLDivElement>) {
    if (draggingDivider.current) rememberEditorWidth(editorWidth);
    draggingDivider.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  function resizeWithKeyboard(event: React.KeyboardEvent<HTMLDivElement>) {
    const currentWidth = Math.min(editorWidth, editorWidthLimit());
    if (editorHidden && (event.key === 'ArrowRight' || event.key === 'End')) { event.preventDefault(); setEditorHidden(false); return; }
    if (event.key === 'ArrowLeft' && currentWidth <= minEditorWidth) { event.preventDefault(); setEditorHidden(true); return; }
    const next = event.key === 'ArrowLeft' ? currentWidth - 24
      : event.key === 'ArrowRight' ? currentWidth + 24
        : event.key === 'Home' ? minEditorWidth
          : event.key === 'End' ? editorWidthLimit() : null;
    if (next === null) return;
    event.preventDefault();
    resizeEditor(next, true);
  }

  const address = publicProjectUrl(subdomain, previewProject && previewSlugs.get(previewProject.id))
    .replace(/^https?:\/\//, '').replace(/\/$/, '');
  const draftState = personal.status === 'loading' ? 'Loading draft…'
    : personal.status === 'error' ? 'Draft unavailable'
      : autosave.status === 'saving' ? 'Saving…'
        : unsaved ? 'Unsaved changes' : 'All changes saved';
  const draftStatus = <p className="lf-draft-state" aria-live="polite" data-state={personal.status !== 'ready' ? personal.status
    : autosave.status === 'saving' ? 'saving' : unsaved ? 'unsaved' : 'saved'}>
    <span className="lf-signal-dot" data-active={autosave.status === 'saving' || personal.status === 'loading'} />
    <span className="lf-draft-text">{draftState}</span>
  </p>;
  const publishControls = accessToken && <div className="lf-publish-slot lf-legacy-context">
    <PublicationControls token={accessToken}
      blocked={invalidPersonalFields ? 'Fix invalid profile or link fields before publishing.' : undefined}
      pending={personal.status !== 'ready' || Boolean(personal.pending) ||
        Object.keys(recordEdits).length > 0 || Boolean(projectEdit)} />
  </div>;

  // Title, save status and Publish live in the app header (one row of chrome). Without a
  // header slot, as in tests that render the builder alone, they keep a bar of their own.
  const studioChrome = <>
    <h1 className="lf-studio-title">Edit your portfolio</h1>
    <div className="lf-studio-actions">{draftStatus}{publishControls}</div>
  </>;

  return (
    <div className="lf-studio" data-view={view} data-section={section} data-editor={editorHidden ? 'hidden' : undefined}>
      <LumiGreeting accessToken={accessToken} onShowMe={() => navigate('About')} onImport={() => navigate('Profile')} />
      {headerSlot ? createPortal(studioChrome, headerSlot) : <header className="lf-studio-bar">{studioChrome}</header>}

      <div className="lf-view-switch lf-segmented" role="group" aria-label="Studio view">
        <button type="button" aria-pressed={view === 'edit'} onClick={() => setView('edit')}><Icon name="edit" size={14} />Edit</button>
        <button type="button" aria-pressed={view === 'preview'} onClick={() => setView('preview')}><Icon name="monitor" size={14} />Preview</button>
      </div>

      <div className="lf-studio-body">
      <nav aria-label="Editor sections" className="lf-nav lf-section-rail">
        {sectionGroups.map(group => (
          <ul key={group.label} className="lf-nav-group" aria-label={group.label}>
            {group.items.map(item => (
              <li key={item} className="lf-nav-item">
                <button type="button" className="lf-nav-button" aria-controls="portfolio-editor"
                  aria-pressed={section === item} aria-expanded={section === item ? !editorHidden : undefined}
                  onClick={() => pressSection(item)}>{item}</button>
                <Icon name={sectionMeta[item].icon} className="lf-nav-icon" />
                {counts[item] ? <span className="lf-nav-meta" aria-hidden="true">{counts[item]}</span> : null}
              </li>
            ))}
          </ul>
        ))}
      </nav>

      <div className="lf-workspace" ref={workspaceRef}
        style={{ '--lf-editor-width': `${editorWidth}px` } as React.CSSProperties}>
        <section className="lf-inspector" id="portfolio-editor" aria-labelledby="section-heading">
          <header className="lf-inspector-head">
            <h2 id="section-heading" className="lf-inspector-title">{section}</h2>
            <p className="lf-inspector-description">{sectionMeta[section].description}</p>
          </header>
          {section !== 'Template' && <StudioGuide guide={guide} ready={personal.status === 'ready' && Boolean(records && projects)} onNavigate={navigate} />}
          <div className="lf-inspector-body" key={section}>
            {personalSection ? (
              <PersonalSection section={personalSection} personal={personal} autosave={autosave} portrait={portrait} accessToken={accessToken}
                onResumeImported={() => { awaitingImport.current = true; personal.reload(); retry(); retryProjects(); }} />
            ) : recordSection ? (
              records ? null : recordsError
                ? <ErrorState message={recordsError} onRetry={retry} />
                : <LoadingState label="Loading saved entries…" />
            ) : section === 'Chatbot' ? (
              <ChatbotSection accessToken={accessToken} firstName={(personal.fields.name || '').trim().split(/\s+/)[0] || 'you'} />
            ) : section === 'Projects' ? (
              projects ? null : projectsError
                ? <ErrorState message="Could not load your projects." onRetry={retryProjects} />
                : <LoadingState label="Loading projects…" />
            ) : <TemplateSection selected={selectedTemplate} onSelect={value => personal.edit('template', value, true)}
              exampleEnabled={showExample} onToggleExample={toggleExample} />}
          </div>
          {projects && <div className="lf-inspector-body lf-inspector-persistent" hidden={section !== 'Projects'}>
            <ProjectsEditor projects={projects} change={change} changeVideo={changeVideo} patchProject={patchProject} imageUrls={projectImages} accessToken={accessToken}
              active={section === 'Projects'}
              onPreview={setProjectEdit} />
          </div>}
          {records && Object.values(recordLabels).map((key) => (
            <div key={`${key}-${recordsEpoch}`} className="lf-inspector-body lf-inspector-persistent" hidden={recordSection !== key}>
              <RecordEditor section={key} saved={records[key]} save={saveRecords} onPreview={previewRecords} accessToken={accessToken} />
            </div>
          ))}
        </section>

        <div className="lf-resize-divider" role="separator" tabIndex={0}
          aria-label="Resize editor and preview" aria-orientation="vertical"
          aria-valuemin={minEditorWidth} aria-valuemax={Math.round(editorWidthLimit())}
          aria-valuenow={editorHidden ? 0 : Math.round(Math.min(editorWidth, editorWidthLimit()))}
          aria-valuetext={editorHidden ? 'Editor hidden' : undefined}
          onPointerDown={startResize} onPointerMove={moveResize} onPointerUp={stopResize}
          onPointerCancel={stopResize} onKeyDown={resizeWithKeyboard} onDoubleClick={() => { setEditorHidden(false); resizeEditor(defaultEditorWidth, true); }} />

        <PreviewCanvas address={address} empty={!exampleActive && !hasPreviewContent}
          revision={contentRevision(displayedContent)}>
          {previewProject ? <ProjectPageFrame as="div" template={displayedContent.template}
            projectName={previewProject.name?.trim() || 'Project'} portfolioName={draft.name?.trim() || subdomain}
            back={<button type="button" className="project-bar-back-link" onClick={() => setPreviewProjectId(undefined)}>
              <span aria-hidden="true">←</span> Back to portfolio</button>}
            repositoryUrl={previewProject.repositoryUrl} status={{ text: 'Preview', tone: 'idle' }}>
            {previewProject.hasVideo
              ? <div className="demo-video demo-video--draft"><DraftProjectMedia project={previewProject} accessToken={accessToken} /></div>
              : <DemoNotice icon="play" title="Your live demo runs here">
                <p>After you publish, visitors who open this page see the running project in this space, with a progress bar while it starts.</p>
                <p className="demo-notice-hint">Add a fallback demo video to the project. It plays here when the live demo can’t run.</p>
              </DemoNotice>}
          </ProjectPageFrame>
            : (exampleActive || hasPreviewContent) && <PortfolioTemplate content={displayedContent}
              portrait={!exampleActive && portrait.url ? <img className="builder-portrait" src={portrait.url} alt="" width={80} height={80} /> : undefined}
              projectAction={project => !exampleActive && previewSlugs.has(project.id) &&
                <button type="button" className="public-demo-jump" onClick={() => setPreviewProjectId(project.id)}
                  aria-label={`${project.kind === 'live' ? 'View live demo of' : 'Watch the demo video of'} ${project.name?.trim() || 'this project'}`}>
                  {project.kind === 'live' ? 'View live demo' : '▶ Watch demo video'}<span aria-hidden="true"> →</span></button>} />}
        </PreviewCanvas>
      </div>
      </div>
    </div>
  );
}

function LoadingState({ label }: { label: string }) {
  return <div className="lf-loading">
    <span className="lf-skeleton" style={{ height: 18, width: '40%' }} />
    <span className="lf-skeleton" style={{ height: 96 }} />
    <span className="lf-skeleton" style={{ height: 96 }} />
    <p role="status" className="lf-sync-line lf-hint"><span className="lf-signal-dot" data-active="true" />{label}</p>
  </div>;
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return <div className="lf-callout" data-tone="danger">
    <Icon name="alert" />
    <div className="lf-callout-body">
      <p role="alert">{message}</p>
      <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={onRetry}>Try again</button>
    </div>
  </div>;
}

export function TemplateSection({ selected, onSelect, exampleEnabled = false, onToggleExample }: {
  selected: string;
  onSelect: (value: TemplateId) => void;
  exampleEnabled?: boolean;
  onToggleExample?: () => void;
}) {
  return <div className="lf-template-picker">
    <p className="lf-hint">Choose a layout. Your details stay the same when you switch templates.</p>
    {onToggleExample &&
      <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm lf-template-example-toggle"
        aria-pressed={exampleEnabled} onClick={onToggleExample}>
        {exampleEnabled ? 'Hide filled example' : 'Show filled example'}
      </button>
    }
    {templateChoices.map(choice => <button key={choice.id} type="button"
      className="lf-template-choice" data-template={choice.id} aria-pressed={selected === choice.id}
      onClick={() => onSelect(choice.id)}>
      <span className="lf-template-diagram" aria-hidden="true">
        <span className="lf-diagram-identity">Identity</span>
        <span className="lf-diagram-projects">Projects</span>
        <span className="lf-diagram-experience">Experience</span>
        <span className="lf-diagram-other">Education · Skills</span>
      </span>
      <span className="lf-template-choice-copy"><strong>{choice.name}</strong>
        <span>{choice.description}</span>
        <span className="lf-template-choice-status">{selected === choice.id ? 'Selected' : 'Select template'}</span>
      </span>
    </button>)}
  </div>;
}
