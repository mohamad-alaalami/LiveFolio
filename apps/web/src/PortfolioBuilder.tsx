import React, { useState } from 'react';
import { RecordEditor, recordLabels, useRecords, type RecordSection, type Entry, type Records } from './RecordSections';
import { ProjectsEditor, DraftProjectMedia, useProjects, type Project } from './ProjectsEditor';
import { PublicationControls } from './Publication';
import { PortfolioTemplate } from './PortfolioTemplate';
import { ImageUpload, useImageAsset } from './ImageAsset';
import { useDraftAutosave } from './useDraftAutosave';
import { usePersonalDraft } from './usePersonalDraft';
import { fieldError, personalFields } from './personalFields.js';

const editablePersonalFields = Object.values(personalFields).flat();

const sections = [
  'Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template',
] as const;

export function PortfolioBuilder({ subdomain, accessToken }: { subdomain: string; accessToken?: string }) {
  const [section, setSection] = useState<typeof sections[number]>('Profile');
  const { records, error: recordsError, retry, save } = useRecords(accessToken);
  const recordSection = section === 'Education' || section === 'Experience' || section === 'Skills'
    ? recordLabels[section] : null;
  const { projects, error: projectsError, change, changeVideo, updateImageFlag, retry: retryProjects } = useProjects(accessToken);
  const personal = usePersonalDraft(accessToken);
  const { fields, draft } = personal;
  const invalidPersonalFields = editablePersonalFields.some(field => fieldError(field, fields[field.key] ?? ''));
  const autosave = useDraftAutosave(personal.pending, personal.save);
  const portrait = useImageAsset('/api/portfolio/portrait', accessToken);
  const activeFields = section === 'Profile' || section === 'About' || section === 'Links'
    ? personalFields[section] : null;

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

  return (
    <div className="builder">
      <header className="builder-heading">
        <h1>Edit your portfolio</h1>
        <p>{subdomain}</p>
        {accessToken && <PublicationControls token={accessToken}
          blocked={invalidPersonalFields ? 'Fix invalid profile or link fields before publishing.' : undefined}
          pending={personal.status !== 'ready' || Boolean(personal.pending) ||
            Object.keys(recordEdits).length > 0 || Boolean(projectEdit)} />}
        <a className="text-link builder-jump" href="#portfolio-preview">Jump to preview ↓</a>
      </header>
      <div className="builder-workspace">
        <div className="builder-controls" id="portfolio-editor">
          <nav aria-label="Editor sections" className="builder-sections">
            {sections.map((item) => (
              <button key={item} type="button" aria-pressed={section === item}
                onClick={() => setSection(item)}>{item}</button>
            ))}
          </nav>
          <section className="builder-fields" aria-labelledby="section-heading">
            <h2 id="section-heading">{section}</h2>
            {activeFields ? (
              <>
                {activeFields.map((field) => {
                  const id = `builder-${field.key}`;
                  const value = fields[field.key] ?? '';
                  const error = fieldError(field, value);
                  const props = {
                    id, value, disabled: personal.status !== "ready", 'aria-invalid': Boolean(error),
                    'aria-describedby': error ? `${id}-error` : undefined,
                    onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
                      const next = event.target.value;
                      personal.edit(field.key, next, !fieldError(field, next));
                    },
                  };
                  return (
                    <div key={field.key}>
                      <label htmlFor={id}>{field.label}</label>
                      {'multiline' in field ? <textarea {...props} rows={5} />
                        : <input {...props} type={'type' in field ? field.type : 'text'} />}
                      {error && <p id={`${id}-error`} className="field-error" role="alert">{error}</p>}
                    </div>
                  );
                })}
                {section === 'Profile' && <ImageUpload label="Upload portrait" asset={portrait} />}
                {personal.status === 'loading' && <p role="status">Loading your draft…</p>}
                {personal.status === 'error' && <>
                  <p role="alert">Could not load your draft.</p>
                  <button type="button" onClick={personal.reload}>Retry loading</button>
                </>}
                {autosave.status === 'saving' && <p role="status">Saving draft…</p>}
                {autosave.status === 'saved' && <p role="status">Draft saved.</p>}
                {autosave.status === 'error' && <>
                  <p role="alert">Could not save your draft. Your edits are still here.</p>
                  <button type="button" onClick={autosave.retry}>Retry save</button>
                </>}
              </>
            ) : recordSection ? (
              records ? null
                : recordsError ? <><p role="alert">{recordsError}</p><button type="button" className="button button-outline" onClick={retry}>Try again</button></>
                  : <p role="status">Loading saved entries…</p>
            ) : section === 'Projects' ? (
              projects ? null : projectsError
                ? <><p role="alert">Could not load your projects.</p><button type="button" className="button button-outline" onClick={retryProjects}>Try again</button></>
                : <p role="status">Loading projects…</p>
            ) : (
              <p>{section === 'Template' ? 'The preview uses the default template.' : `No ${section.toLowerCase()} added yet.`}</p>
            )}
            {projects && <div hidden={section !== 'Projects'}><ProjectsEditor projects={projects} change={change} changeVideo={changeVideo} accessToken={accessToken} updateImageFlag={updateImageFlag} onPreview={setProjectEdit} /></div>}
            {records && Object.values(recordLabels).map((key) => (
              <div key={key} hidden={recordSection !== key}>
                <RecordEditor section={key} saved={records[key]} save={saveRecords} onPreview={previewRecords} />
              </div>
            ))}
          </section>
        </div>
        <section id="portfolio-preview" className="builder-preview" aria-labelledby="preview-heading" tabIndex={-1}>
          <div className="builder-preview-header">
            <h2 id="preview-heading">Portfolio preview</h2>
            <a className="text-link builder-jump" href="#portfolio-editor">Back to editor ↑</a>
          </div>
          <div className="builder-preview-page">
            {!hasPreviewContent && <p className="builder-preview-empty">Add a name and bio to start your preview.</p>}
            <PortfolioTemplate content={previewContent}
              portrait={portrait.url ? <img className="builder-portrait" src={portrait.url} alt="" /> : undefined}
              projectMedia={(id) => {
                const project = projects?.find(item => item.id === id);
                return project ? <DraftProjectMedia project={project} accessToken={accessToken} /> : undefined;
              }} />
          </div>
        </section>
      </div>
    </div>
  );
}
