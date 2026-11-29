import React, { type ReactNode } from 'react';

import { mediaUrl, webUrl, type PortfolioContent } from './portfolioContent';
import { BentoPortfolio, ConsolePortfolio, DemoToggle, IndexPortfolio, ProjectImage, ShowcasePortfolio, SiteLink } from './templateLayouts';
import { templateId } from './templates';
import { LiveFolioCredit } from './LiveFolioCredit';

export { mediaUrl, webUrl, type PortfolioContent } from './portfolioContent';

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
        {portrait ?? (portraitUrl ? <img src={portraitUrl} alt={`Portrait of ${content.name?.trim() || 'the owner'}`} />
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
          <div className="bold-project-visual">{screenshot ? <ProjectImage project={project} />
            : <span aria-hidden="true">{String(index + 1).padStart(2, '0')}</span>}</div>
          <div className="bold-project-copy"><span className="bold-row-label">Project {String(index + 1).padStart(2, '0')}</span>
            <h5>{project.name}</h5>{project.description?.trim() && <p>{project.description}</p>}
            {repo && <a href={repo}>Repository ↗</a>}
            <SiteLink project={project} />
            {projectAction?.(project)}
          </div>
          {video && (screenshot ? <DemoToggle project={project} />
            : <video src={video} controls playsInline preload="none" aria-label={`Demo of ${project.name}`} />)}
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
    <LiveFolioCredit />
  </article>;
}

export function PortfolioTemplate({ content, portrait, projectMedia, projectAction }: {
  content: PortfolioContent;
  portrait?: ReactNode;
  projectMedia?: (id: string) => ReactNode;
  projectAction?: (project: NonNullable<PortfolioContent["projects"]>[number]) => ReactNode;
}) {
  const Layout = { index: IndexPortfolio, showcase: ShowcasePortfolio, console: ConsolePortfolio,
    bento: BentoPortfolio, bold: BoldPortfolio }[templateId(content.template)];
  return <Layout content={content} portrait={portrait} projectMedia={projectMedia} projectAction={projectAction} />;
}
