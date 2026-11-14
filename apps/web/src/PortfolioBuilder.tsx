import React, { useState } from 'react';
import { RecordEditor, RecordPreview, recordLabels, useRecords } from './RecordSections';
import { ProjectsEditor, ProjectsPreview, useProjects } from './ProjectsEditor';
import { ImageUpload, useImageAsset } from './ImageAsset';
import { fieldError, personalFields } from './personalFields.js';

const sections = [
  'Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template',
] as const;

export function PortfolioBuilder({ subdomain, accessToken }: { subdomain: string; accessToken?: string }) {
  const [section, setSection] = useState<typeof sections[number]>('Profile');
  const { records, error: recordsError, retry, save } = useRecords(accessToken);
  const recordSection = section === 'Education' || section === 'Experience' || section === 'Skills'
    ? recordLabels[section] : null;
  const { projects, error: projectsError, change, changeVideo, updateImageFlag, retry: retryProjects } = useProjects(accessToken);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [draft, setDraft] = useState<Record<string, string>>({});
  const portrait = useImageAsset('/api/portfolio/portrait', accessToken);
  const activeFields = section === 'Profile' || section === 'About' || section === 'Links'
    ? personalFields[section] : null;

  const links = personalFields.Links.filter((field) => draft[field.key]);

  return (
    <div className="builder">
      <header className="builder-heading">
        <h1>Edit your portfolio</h1>
        <p>{subdomain}</p>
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
                    id, value, 'aria-invalid': Boolean(error),
                    'aria-describedby': error ? `${id}-error` : undefined,
                    onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
                      const next = event.target.value;
                      setFields((previous) => ({ ...previous, [field.key]: next }));
                      if (!fieldError(field, next)) {
                        setDraft((previous) => ({ ...previous, [field.key]: next.trim() }));
                      }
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
                <p>Text changes are for preview only.</p>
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
            {projects && <div hidden={section !== 'Projects'}><ProjectsEditor projects={projects} change={change} changeVideo={changeVideo} accessToken={accessToken} updateImageFlag={updateImageFlag} /></div>}
            {records && Object.values(recordLabels).map((key) => (
              <div key={key} hidden={recordSection !== key}>
                <RecordEditor section={key} saved={records[key]} save={save} />
              </div>
            ))}
          </section>
        </div>
        <section id="portfolio-preview" className="builder-preview" aria-labelledby="preview-heading" tabIndex={-1}>
          <div className="builder-preview-header">
            <h2 id="preview-heading">Portfolio preview</h2>
            <a className="text-link builder-jump" href="#portfolio-editor">Back to editor ↑</a>
          </div>
          <article className="builder-preview-page">
            {portrait.url ? <img className="builder-portrait" src={portrait.url} alt="" /> : (
              <div className="builder-preview-avatar" aria-hidden="true">
                {(draft.name || subdomain).slice(0, 2).toUpperCase()}
              </div>
            )}
            <h3>{draft.name || 'Your name'}</h3>
            {draft.title && <p className="builder-preview-title">{draft.title}</p>}
            {draft.about ? <p>{draft.about}</p> : <p>Add a name and bio to see how they look here.</p>}
            {links.length > 0 && (
              <ul className="builder-contact" aria-label="Contact links">
                {links.map(({ key, label }) => (
                  <li key={key}>
                    <a href={key === 'email' ? `mailto:${encodeURIComponent(draft[key])}` : new URL(draft[key]).href}>
                      {key === 'email' ? draft[key] : label.replace(' URL', '')}
                    </a>
                  </li>
                ))}
              </ul>
            )}
            <RecordPreview records={records} />
            <ProjectsPreview projects={projects} accessToken={accessToken} />
          </article>
        </section>
      </div>
    </div>
  );
}
