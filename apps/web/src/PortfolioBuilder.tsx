import React, { useState } from 'react';
import { RecordEditor, recordLabels, useRecords, type RecordSection, type Entry, type Records } from './RecordSections';
import { ProjectsEditor, DraftProjectMedia, useProjects, type Project } from './ProjectsEditor';
import { PublicationControls, publicPortfolioUrl } from './Publication';
import { PortfolioTemplate } from './PortfolioTemplate';
import { useImageAsset } from './ImageAsset';
import { useDraftAutosave } from './useDraftAutosave';
import { usePersonalDraft } from './usePersonalDraft';
import { fieldError, personalFields } from './personalFields.js';
import { Icon } from './ui/Icon';
import { sectionFromSearch, sectionGroups, sectionMeta, type Section } from './studio/sections';
import { portfolioGuide } from './studio/guide';
import { StudioGuide } from './studio/StudioGuide';
import { PreviewCanvas, contentRevision } from './studio/PreviewCanvas';
import { PersonalSection } from './studio/PersonalSection';

const editablePersonalFields = Object.values(personalFields).flat();

export function PortfolioBuilder({ subdomain, accessToken }: { subdomain: string; accessToken?: string }) {
  const [section, setSection] = useState<Section>(() =>
    typeof window === 'undefined' ? 'Profile' : sectionFromSearch(window.location.search));
  const [view, setView] = useState<'edit' | 'preview'>('edit');
  const { records, error: recordsError, retry, save } = useRecords(accessToken);
  const recordSection = section === 'Education' || section === 'Experience' || section === 'Skills'
    ? recordLabels[section] : null;
  const { projects, error: projectsError, change, changeVideo, updateImageFlag, markDeployed, retry: retryProjects } = useProjects(accessToken);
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
    projects: displayedProjects?.map(({ id, name, description, repositoryUrl, screenshotUrl, hasImage }) => ({
      id, name, description, repositoryUrl, screenshotUrl: hasImage ? undefined : screenshotUrl,
    })),
  };
  const hasPreviewContent = Boolean(
    Object.values(draft).some(Boolean) || portrait.url || displayedProjects?.some(project => project.name?.trim())
    || Object.values(displayedRecords).some(entries => entries.some(entry => entry.name.trim()))
  );
  const unsaved = Boolean(personal.pending) || Object.keys(recordEdits).length > 0 || Boolean(projectEdit);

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
    setSection(next);
    setView('edit');
    const url = new URL(window.location.href);
    url.searchParams.set('section', next.toLowerCase());
    window.history.replaceState(window.history.state, '', url);
  }

  const address = publicPortfolioUrl(subdomain).replace(/^https?:\/\//, '').replace(/\/$/, '');
  const draftState = personal.status === 'loading' ? 'Loading draft'
    : personal.status === 'error' ? 'Draft unavailable'
      : autosave.status === 'saving' ? 'Saving…'
        : unsaved ? 'Unsaved changes' : 'All changes saved';

  return (
    <div className="lf-studio" data-view={view}>
      <header className="lf-studio-bar">
        <div className="lf-studio-identity">
          <h1 className="lf-studio-title">Edit your portfolio</h1>
          <p className="lf-studio-address"><Icon name="globe" size={14} /><span className="lf-code" translate="no">{address}</span></p>
          <p className="lf-draft-state" data-state={personal.status !== 'ready' ? personal.status
            : autosave.status === 'saving' ? 'saving' : unsaved ? 'unsaved' : 'saved'}>
            <span className="lf-signal-dot" data-active={autosave.status === 'saving' || personal.status === 'loading'} />
            {draftState}
          </p>
        </div>
        {accessToken && <div className="lf-publish-slot lf-legacy-context">
          {/* Publish controls are owned by the publishing workstream: rendered as-is. */}
          <PublicationControls token={accessToken}
            blocked={invalidPersonalFields ? 'Fix invalid profile or link fields before publishing.' : undefined}
            pending={personal.status !== 'ready' || Boolean(personal.pending) ||
              Object.keys(recordEdits).length > 0 || Boolean(projectEdit)} />
        </div>}
      </header>

      <div className="lf-view-switch lf-segmented" role="group" aria-label="Studio view">
        <button type="button" aria-pressed={view === 'edit'} onClick={() => setView('edit')}><Icon name="edit" size={14} />Edit</button>
        <button type="button" aria-pressed={view === 'preview'} onClick={() => setView('preview')}><Icon name="monitor" size={14} />Preview</button>
      </div>

      <div className="lf-workspace">
        <div className="lf-rail">
          <nav aria-label="Editor sections" className="lf-nav">
            {sectionGroups.map(group => (
              <div key={group.label} className="lf-nav-group">
                <p className="lf-nav-group-label" aria-hidden="true">{group.label}</p>
                <ul>
                  {group.items.map(item => (
                    <li key={item} className="lf-nav-item">
                      <button type="button" className="lf-nav-button" aria-controls="portfolio-editor"
                        aria-pressed={section === item} onClick={() => navigate(item)}>{item}</button>
                      <Icon name={sectionMeta[item].icon} className="lf-nav-icon" />
                      {counts[item] ? <span className="lf-nav-meta" aria-hidden="true">{counts[item]}</span> : null}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
          <StudioGuide guide={guide} ready={personal.status === 'ready' && Boolean(records && projects)} onNavigate={navigate} />
        </div>

        <section className="lf-inspector" id="portfolio-editor" aria-labelledby="section-heading">
          <header className="lf-inspector-head">
            <h2 id="section-heading" className="lf-inspector-title">{section}</h2>
            <p className="lf-inspector-description">{sectionMeta[section].description}</p>
          </header>
          <div className="lf-inspector-body" key={section}>
            {personalSection ? (
              <PersonalSection section={personalSection} personal={personal} autosave={autosave} portrait={portrait} />
            ) : recordSection ? (
              records ? null : recordsError
                ? <ErrorState message={recordsError} onRetry={retry} />
                : <LoadingState label="Loading saved entries…" />
            ) : section === 'Projects' ? (
              projects ? null : projectsError
                ? <ErrorState message="Could not load your projects." onRetry={retryProjects} />
                : <LoadingState label="Loading projects…" />
            ) : <TemplateSection />}
          </div>
          {projects && <div className="lf-inspector-body lf-inspector-persistent" hidden={section !== 'Projects'}>
            <ProjectsEditor projects={projects} change={change} changeVideo={changeVideo} accessToken={accessToken}
              updateImageFlag={updateImageFlag} markDeployed={markDeployed} onPreview={setProjectEdit} />
          </div>}
          {records && Object.values(recordLabels).map((key) => (
            <div key={key} className="lf-inspector-body lf-inspector-persistent" hidden={recordSection !== key}>
              <RecordEditor section={key} saved={records[key]} save={saveRecords} onPreview={previewRecords} />
            </div>
          ))}
        </section>

        <PreviewCanvas address={address} empty={!hasPreviewContent} revision={contentRevision(previewContent)}>
          <PortfolioTemplate content={previewContent}
            portrait={portrait.url ? <img className="builder-portrait" src={portrait.url} alt="" /> : undefined}
            projectMedia={(id) => {
              const project = projects?.find(item => item.id === id);
              return project ? <DraftProjectMedia project={project} accessToken={accessToken} /> : undefined;
            }} />
        </PreviewCanvas>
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

function TemplateSection() {
  return <div className="lf-template-card" aria-current="true">
    <div className="lf-template-thumb" aria-hidden="true">
      <span className="lf-tt-avatar" />
      <span className="lf-tt-name" />
      <span className="lf-tt-line" />
      <span className="lf-tt-block" />
      <span className="lf-tt-block" />
      <span className="lf-tt-chips"><i /><i /><i /></span>
    </div>
    <div className="lf-template-body">
      <div className="lf-template-title-row">
        <h3 className="lf-template-name">Default template</h3>
        <span className="lf-badge" data-tone="ink">In use</span>
      </div>
      <p>The preview uses the default template.</p>
      <p className="lf-hint">Your profile leads, followed by projects, experience, education, and skills. Empty sections are left out of the published page.</p>
    </div>
  </div>;
}
