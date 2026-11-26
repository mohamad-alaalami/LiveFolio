import React, { type ReactNode } from 'react';

type Detail = {
  name: string;
  organization?: string;
  start?: string | null;
  end?: string | null;
  description?: string;
};

export type PortfolioContent = {
  template?: 'classic' | 'split' | 'spotlight';
  name?: string;
  title?: string;
  about?: string;
  portraitUrl?: string;
  email?: string;
  website?: string;
  github?: string;
  linkedin?: string;
  education?: Detail[];
  experience?: Detail[];
  skills?: Detail[];
  projects?: {
    id: string;
    name?: string;
    description?: string;
    repositoryUrl?: string | null;
    screenshotUrl?: string | null;
    videoUrl?: string | null;
    kind?: 'regular' | 'live';
    canLaunch?: boolean;
  }[];
};

function webUrl(value?: string | null) {
  try {
    const url = new URL(value ?? '');
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href;
  } catch {
    return undefined;
  }
}

function mediaUrl(value?: string | null) {
  return value?.startsWith('/api/public/portfolios/') ? value : webUrl(value);
}

function Timeline({ title, entries = [] }: { title: string; entries?: Detail[] }) {
  const visible = entries.filter(entry => entry.name?.trim());
  if (!visible.length) return null;
  return (
    <section className="portfolio-section">
      <h4>{title}</h4>
      <ul className="portfolio-timeline">
        {visible.map((entry, index) => (
          <li key={index}>
            <strong>{entry.name}</strong>
            {entry.organization?.trim() && <span> · {entry.organization}</span>}
            {entry.start && <p className="portfolio-dates">{entry.start}{entry.end ? ` – ${entry.end}` : ''}</p>}
            {entry.description?.trim() && <p>{entry.description}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function PortfolioTemplate({ content, portrait, projectMedia, projectAction }: {
  content: PortfolioContent;
  portrait?: ReactNode;
  projectMedia?: (id: string) => ReactNode;
  projectAction?: (project: NonNullable<PortfolioContent["projects"]>[number]) => ReactNode;
}) {
  const name = content.name?.trim();
  const email = content.email?.trim();
  const portraitUrl = mediaUrl(content.portraitUrl);
  const links = [
    ['Personal site', webUrl(content.website)], ['GitHub', webUrl(content.github)],
    ['LinkedIn', webUrl(content.linkedin)],
  ];
  const skills = content.skills?.filter(entry => entry.name?.trim()) ?? [];
  const projects = content.projects?.filter(project => project.name?.trim()) ?? [];

  return (
    <article className={`portfolio-template portfolio-template--${['split', 'spotlight'].includes(content.template ?? '') ? content.template : 'classic'}`}>
      <header className="portfolio-template-header">
        {portrait ?? (portraitUrl && <img className="builder-portrait" src={portraitUrl} alt="" />)}
        <h3>{name || 'Developer portfolio'}</h3>
        {content.title?.trim() && <p className="portfolio-title">{content.title}</p>}
        {(email || links.some(([, url]) => url)) && (
          <ul className="builder-contact" aria-label="Contact links">
            {email && <li><a href={`mailto:${encodeURIComponent(email)}`}>{email}</a></li>}
            {links.map(([label, url]) => url && <li key={label}><a href={url}>{label}</a></li>)}
          </ul>
        )}
      </header>
      {content.about?.trim() && <section className="portfolio-section"><h4>About</h4><p>{content.about}</p></section>}
      {projects.length > 0 && (
        <section className="portfolio-section portfolio-project-section">
          <h4>Projects</h4>
          <ul className="portfolio-projects">
            {projects.map(project => {
              const repo = webUrl(project.repositoryUrl);
              const video = mediaUrl(project.videoUrl);
              return <li key={project.id}>
                <h5>{project.name}</h5>
                {project.description?.trim() && <p>{project.description}</p>}
                {repo && <a href={repo}>Repository</a>}
                {video && <video className="project-preview-image" src={video} controls playsInline preload="none" aria-label={`Demo of ${project.name}`} />}
                {projectMedia?.(project.id)}
                {projectAction?.(project)}
              </li>;
            })}
          </ul>
        </section>
      )}
      <Timeline title="Experience" entries={content.experience} />
      <Timeline title="Education" entries={content.education} />
      {skills.length > 0 && (
        <section className="portfolio-section">
          <h4>Skills</h4>
          <ul className="portfolio-skills">{skills.map((skill, index) => <li key={index}>{skill.name}</li>)}</ul>
        </section>
      )}
    </article>
  );
}
