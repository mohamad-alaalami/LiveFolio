import React, { useState } from 'react';

const sections = [
  'Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template',
] as const;

export function PortfolioBuilder({ subdomain }: { subdomain: string }) {
  const [section, setSection] = useState<typeof sections[number]>('Profile');
  const [name, setName] = useState('');
  const [about, setAbout] = useState('');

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
            {section === 'Profile' ? (
              <>
                <label htmlFor="builder-name">Display name</label>
                <input id="builder-name" value={name} maxLength={100}
                  onChange={(event) => setName(event.target.value)} />
                <p>Changes here are for preview only.</p>
              </>
            ) : section === 'About' ? (
              <>
                <label htmlFor="builder-about">Short bio</label>
                <textarea id="builder-about" value={about} maxLength={500} rows={5}
                  onChange={(event) => setAbout(event.target.value)} />
                <p>Changes here are for preview only.</p>
              </>
            ) : (
              <p>{section === 'Template' ? 'The preview uses the default template.' : `No ${section.toLowerCase()} added yet.`}</p>
            )}
          </section>
        </div>
        <section id="portfolio-preview" className="builder-preview" aria-labelledby="preview-heading" tabIndex={-1}>
          <div className="builder-preview-header">
            <h2 id="preview-heading">Portfolio preview</h2>
            <a className="text-link builder-jump" href="#portfolio-editor">Back to editor ↑</a>
          </div>
          <article className="builder-preview-page">
            <div className="builder-preview-avatar" aria-hidden="true">
              {(name.trim() || subdomain).slice(0, 2).toUpperCase()}
            </div>
            <h3>{name.trim() || 'Your name'}</h3>
            {about.trim() ? <p>{about.trim()}</p> : <p>Add a name and bio to see how they look here.</p>}
          </article>
        </section>
      </div>
    </div>
  );
}
