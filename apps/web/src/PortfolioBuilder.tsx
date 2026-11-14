import React, { useEffect, useState } from 'react';
import { RecordEditor, RecordPreview, recordLabels, useRecords } from './RecordSections';
import { ProjectsEditor, ProjectsPreview, useProjects } from './ProjectsEditor';
import { fieldError, personalFields, portraitError } from './personalFields.js';

const sections = [
  'Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template',
] as const;

export function PortfolioBuilder({ subdomain, accessToken }: { subdomain: string; accessToken?: string }) {
  const [section, setSection] = useState<typeof sections[number]>('Profile');
  const { records, error: recordsError, retry, save } = useRecords(accessToken);
  const recordSection = section === 'Education' || section === 'Experience' || section === 'Skills'
    ? recordLabels[section] : null;
  const { projects, error: projectsError, change, changeVideo, retry: retryProjects } = useProjects(accessToken);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [portrait, setPortrait] = useState<File | null>(null);
  const [portraitUrl, setPortraitUrl] = useState('');
  const [photoError, setPhotoError] = useState('');
  const activeFields = section === 'Profile' || section === 'About' || section === 'Links'
    ? personalFields[section] : null;

  useEffect(() => {
    if (!portrait) {
      setPortraitUrl('');
      return;
    }
    // Local preview only. The future S3 upload uses an owner-scoped URL from FastAPI.
    const url = URL.createObjectURL(portrait);
    const image = new Image();
    image.onload = () => setPortraitUrl(url);
    image.onerror = () => {
      setPortraitUrl('');
      setPhotoError('This image could not be opened. Choose another file.');
    };
    image.src = url;
    return () => {
      image.onload = image.onerror = null;
      URL.revokeObjectURL(url);
    };
  }, [portrait]);

  function selectPortrait(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const error = portraitError(file);
    setPhotoError(error);
    if (!error) {
      setPortraitUrl('');
      setPortrait(file);
    }
  }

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
                {section === 'Profile' && (
                  <>
                    <label htmlFor="builder-portrait">Portrait</label>
                    <input id="builder-portrait" type="file" accept="image/jpeg,image/png,image/webp"
                      aria-describedby={photoError ? 'portrait-error' : 'portrait-hint'}
                      aria-invalid={Boolean(photoError)} onChange={selectPortrait} />
                    <p id="portrait-hint">JPEG, PNG, or WebP. Up to 5 MB.</p>
                    {photoError && <p id="portrait-error" className="field-error" role="alert">{photoError}</p>}
                    {portrait && <button className="button button-outline" type="button" onClick={() => {
                      setPortrait(null);
                      setPortraitUrl('');
                      setPhotoError('');
                    }}>Remove portrait</button>}
                  </>
                )}
                <p>Changes here are for preview only.</p>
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
            {projects && <div hidden={section !== 'Projects'}><ProjectsEditor projects={projects} change={change} changeVideo={changeVideo} /></div>}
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
            {portraitUrl ? <img className="builder-portrait" src={portraitUrl} alt="" /> : (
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
