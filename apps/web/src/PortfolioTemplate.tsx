import React, { type ReactNode } from 'react';

type Detail = {
  name: string;
  organization?: string;
  start?: string | null;
  end?: string | null;
  description?: string;
};

export type PortfolioContent = {
  template?: 'classic' | 'split' | 'spotlight' | 'bold';
  name?: string;
  title?: string;
  about?: string;
  portraitUrl?: string;
  email?: string;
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

export function webUrl(value?: string | null) {
  try {
    const url = new URL(value ?? '');
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href;
  } catch {
    return undefined;
  }
}

// Same-site media: the API locally, the static copy (/published/<name>/media/) in AWS.
export function mediaUrl(value?: string | null) {
  return value?.startsWith('/api/public/portfolios/') || value?.startsWith('/published/') ? value : webUrl(value);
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

function BoldPortfolio({ content, portrait, projectMedia, projectAction }: {
  content: PortfolioContent;
  portrait?: ReactNode;
  projectMedia?: (id: string) => ReactNode;
  projectAction?: (project: NonNullable<PortfolioContent['projects']>[number]) => ReactNode;
}) {
  const projects = content.projects?.filter(project => project.name?.trim()) ?? [];
  const experience = content.experience?.filter(entry => entry.name?.trim()) ?? [];
  const education = content.education?.filter(entry => entry.name?.trim()) ?? [];
  const skills = content.skills?.filter(entry => entry.name?.trim()) ?? [];
  const portraitUrl = mediaUrl(content.portraitUrl);
  const links = [
    ['GitHub', webUrl(content.github)], ['LinkedIn', webUrl(content.linkedin)],
  ] as const;
  return <article id="bold-top" className="portfolio-template portfolio-template--bold">
    <nav className="bold-nav" aria-label="Portfolio sections">
      <a href="#bold-top">Home</a>
      {projects.length > 0 && <a href="#bold-projects">Projects</a>}
      {experience.length > 0 && <a href="#bold-experience">Experience</a>}
      {skills.length > 0 && <a href="#bold-skills">Skills</a>}
    </nav>
    <header className="bold-intro">
      <div className="bold-portrait">
        {portrait ?? (portraitUrl ? <img src={portraitUrl} alt="" />
          : <span aria-hidden="true">{(content.name?.trim() || 'Y').charAt(0).toUpperCase()}</span>)}
      </div>
      <h3>{content.name?.trim() || 'Your name'}</h3>
      {content.title?.trim() && <p>{content.title}</p>}
      <div className="bold-intro-links">
        {content.email?.trim() && <a href={`mailto:${encodeURIComponent(content.email.trim())}`}>Email ↗</a>}
        {links.map(([label, url]) => url && <a key={label} href={url}>{label} ↗</a>)}
      </div>
    </header>
    <section className="bold-hero" aria-labelledby="bold-hero-heading">
      <span className="bold-eyebrow">Developer / Portfolio</span>
      <h4 id="bold-hero-heading">{content.title?.trim() || 'Building things that matter.'}</h4>
      {content.about?.trim() && <p>{content.about}</p>}
      <dl className="bold-numbers">
        {projects.length > 0 && <div><dd>{String(projects.length).padStart(2, '0')}</dd><dt>Projects</dt></div>}
        {experience.length > 0 && <div><dd>{String(experience.length).padStart(2, '0')}</dd><dt>Roles</dt></div>}
        {skills.length > 0 && <div><dd>{String(skills.length).padStart(2, '0')}</dd><dt>Skills</dt></div>}
      </dl>
    </section>
    {(projects.length > 0 || skills.length > 0) && <div className="bold-feature-grid">
      {projects.length > 0 && <a className="bold-feature bold-feature--orange" href="#bold-projects"><span>01 / Explore</span><strong>Selected<br />projects</strong><span aria-hidden="true">↗</span></a>}
      {skills.length > 0 && <a className="bold-feature bold-feature--lime" href="#bold-skills"><span>02 / Discover</span><strong>Tools &amp;<br />skills</strong><span aria-hidden="true">↗</span></a>}
    </div>}
    {projects.length > 0 && <section id="bold-projects" className="bold-section">
      <h4><span>Selected</span> projects</h4>
      <ul className="bold-project-list">{projects.map((project, index) => {
        const screenshot = mediaUrl(project.screenshotUrl);
        // A live project's video is its fallback demo, shown on the project's own page.
        const video = project.kind === 'live' ? undefined : mediaUrl(project.videoUrl);
        const repo = webUrl(project.repositoryUrl);
        return <li key={project.id}>
          <div className="bold-project-visual">{screenshot ? <img src={screenshot} alt="" loading="lazy" />
            : <span aria-hidden="true">{String(index + 1).padStart(2, '0')}</span>}</div>
          <div className="bold-project-copy"><span className="bold-row-label">Project {String(index + 1).padStart(2, '0')}</span>
            <h5>{project.name}</h5>{project.description?.trim() && <p>{project.description}</p>}
            {repo && <a href={repo}>Repository ↗</a>}
            {projectAction?.(project)}
          </div>
          {video && <video src={video} controls playsInline preload="none" aria-label={`Demo of ${project.name}`} />}
          {projectMedia?.(project.id)}
        </li>;
      })}</ul>
    </section>}
    {experience.length > 0 && <section id="bold-experience" className="bold-section">
      <h4><span>Work</span> experience</h4>
      <ul className="bold-experience-list">{experience.map((entry, index) => <li key={index}>
        <div><strong>{entry.name}</strong>{entry.organization?.trim() && <span>{entry.organization}</span>}</div>
        {entry.description?.trim() && <p>{entry.description}</p>}
        {(entry.start || entry.end) && <time>{entry.start}{entry.end ? ` – ${entry.end}` : ''}</time>}
      </li>)}</ul>
    </section>}
    {skills.length > 0 && <section id="bold-skills" className="bold-section">
      <h4><span>Tools &amp;</span> skills</h4>
      <ul className="bold-skill-list">{skills.map((entry, index) => <li key={index}>{entry.name}</li>)}</ul>
    </section>}
    {education.length > 0 && <section className="bold-section">
      <h4><span>Learning</span> &amp; education</h4>
      <ul className="bold-experience-list">{education.map((entry, index) => <li key={index}>
        <div><strong>{entry.name}</strong>{entry.organization?.trim() && <span>{entry.organization}</span>}</div>
        {entry.description?.trim() && <p>{entry.description}</p>}
        {(entry.start || entry.end) && <time>{entry.start}{entry.end ? ` – ${entry.end}` : ''}</time>}
      </li>)}</ul>
    </section>}
    {content.email?.trim() && <footer className="bold-contact"><span>Have something in mind?</span>
      <a href={`mailto:${encodeURIComponent(content.email.trim())}`}>Let’s talk ↗</a></footer>}
  </article>;
}

export function PortfolioTemplate({ content, portrait, projectMedia, projectAction }: {
  content: PortfolioContent;
  portrait?: ReactNode;
  projectMedia?: (id: string) => ReactNode;
  projectAction?: (project: NonNullable<PortfolioContent["projects"]>[number]) => ReactNode;
}) {
  if (content.template === 'bold') return <BoldPortfolio content={content} portrait={portrait}
    projectMedia={projectMedia} projectAction={projectAction} />;
  const name = content.name?.trim();
  const email = content.email?.trim();
  const portraitUrl = mediaUrl(content.portraitUrl);
  const links = [
    ['GitHub', webUrl(content.github)], ['LinkedIn', webUrl(content.linkedin)],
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
              const video = project.kind === 'live' ? undefined : mediaUrl(project.videoUrl);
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
