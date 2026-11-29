import React, { useState, type ReactNode } from 'react';
import {
  mediaUrl, period, portfolioParts, projectVideo, webUrl, type PortfolioContent, type PortfolioProject,
} from './portfolioContent';
import { LiveFolioCredit } from './LiveFolioCredit';

// The four layouts added in 2026-11: Index, Showcase, Console and Bento (styles in
// design/templates.css). Each fills the width it is given, from a phone to a wide
// screen, in the studio preview (container queries) and on the published page.

type LayoutProps = {
  content: PortfolioContent;
  portrait?: ReactNode;
  projectMedia?: (id: string) => ReactNode;
  projectAction?: (project: PortfolioProject) => ReactNode;
};

const pad = (value: number) => String(value).padStart(2, '0');

function Portrait({ portrait, url, name }: { portrait?: ReactNode; url?: string; name: string }) {
  return <>{portrait ?? (url ? <img src={url} alt={`Portrait of ${name}`} /> : <span aria-hidden="true">{name.charAt(0).toUpperCase()}</span>)}</>;
}

// A project's photo fills its image slot. When it also has a demo video, the video sits
// behind a "Watch demo" button under the photo; without a photo the video takes the slot.
export function ProjectImage({ project }: { project: PortfolioProject }) {
  return <img src={mediaUrl(project.screenshotUrl)} alt={project.imageAlt?.trim() ?? ''} loading="lazy" />;
}

export function DemoToggle({ project }: { project: PortfolioProject }) {
  const [open, setOpen] = useState(false);
  const video = projectVideo(project);
  if (!video || !mediaUrl(project.screenshotUrl)) return null;
  return <div className="tpl-demo-toggle">
    <button type="button" aria-expanded={open} onClick={() => setOpen(value => !value)}>
      {open ? 'Hide demo' : '▶ Watch demo'}</button>
    {open && <video src={video} controls autoPlay playsInline aria-label={`Demo of ${project.name}`} />}
  </div>;
}

function ProjectVisual({ project }: { project: PortfolioProject }) {
  const video = projectVideo(project);
  const screenshot = mediaUrl(project.screenshotUrl);
  if (screenshot) return <ProjectImage project={project} />;
  if (video) return <video src={video} controls playsInline preload="metadata" aria-label={`Demo of ${project.name}`} />;
  return <span className="tpl-monogram" aria-hidden="true">{project.name?.trim().charAt(0).toUpperCase()}</span>;
}

// Where the project already runs, if the owner added it.
export function SiteLink({ project, className }: { project: PortfolioProject; className?: string }) {
  const site = webUrl(project.siteUrl);
  return site ? <a className={className ? `tpl-site-link ${className}` : 'tpl-site-link'} href={site}
    target="_blank" rel="noopener noreferrer">Visit site ↗</a> : null;
}

function liveCount(projects: PortfolioProject[]) {
  return projects.filter(project => project.kind === 'live').length;
}

// ------------------------------------------------------------------ Index

export function IndexPortfolio({ content, portrait, projectMedia, projectAction }: LayoutProps) {
  const { name, title, about, email, portraitUrl, links, projects, experience, education, skills } = portfolioParts(content);
  const live = liveCount(projects);
  return <article id="index-top" className="tpl tpl-index">
    <nav className="tpl-index-nav" aria-label="Portfolio sections">
      <a className="tpl-index-brand" href="#index-top">{name}</a>
      <div>
        {projects.length > 0 && <a href="#index-work">Work</a>}
        {experience.length > 0 && <a href="#index-experience">Experience</a>}
        {links.map(([label, url]) => <a key={label} href={url}>{label} ↗</a>)}
      </div>
    </nav>
    <header className="tpl-index-hero">
      <div className="tpl-index-identity">
        {(portrait || portraitUrl) && <div className="tpl-index-portrait"><Portrait portrait={portrait} url={portraitUrl} name={name} /></div>}
        {title && <p className="tpl-index-kicker">{title}</p>}
        <h3 className="tpl-index-name">{name}</h3>
      </div>
      <div className="tpl-index-intro">
        {about && <p>{about}</p>}
        {(email || projects.length > 0) && <div className="tpl-index-actions">
          {email && <a className="tpl-index-button" href={`mailto:${encodeURIComponent(email)}`}>Email me</a>}
          {projects.length > 0 && <a className="tpl-index-button tpl-index-button--quiet" href="#index-work">See the work</a>}
        </div>}
      </div>
    </header>

    {projects.length > 0 && <section id="index-work" className="tpl-index-section">
      <div className="tpl-index-heading">
        <h4>Selected work</h4>
        <span>{projects.length} {projects.length === 1 ? 'project' : 'projects'}{live > 0 ? ` · ${live} live` : ''}</span>
      </div>
      <ol className="tpl-index-projects">{projects.map((project, index) => {
        const repo = webUrl(project.repositoryUrl);
        const video = projectVideo(project);
        const screenshot = mediaUrl(project.screenshotUrl);
        return <li key={project.id}>
          <span className="tpl-index-number">{pad(index + 1)}</span>
          <div className="tpl-index-project-title">
            <h5>{project.name}</h5>
            {project.kind === 'live' ? <span className="tpl-index-tag tpl-index-tag--live">Live demo</span>
              : video ? <span className="tpl-index-tag">Demo video</span> : null}
          </div>
          <p className="tpl-index-project-text">{project.description?.trim()}</p>
          <div className="tpl-index-project-actions">
            {projectAction?.(project)}
            {repo && <a className="tpl-index-code" href={repo}>Code</a>}
            <SiteLink project={project} className="tpl-index-code" />
          </div>
          {(video || screenshot) && <div className="tpl-index-media">
            {screenshot ? <ProjectImage project={project} />
              : <video src={video} controls playsInline preload="metadata" aria-label={`Demo of ${project.name}`} />}
          </div>}
          <DemoToggle project={project} />
          {projectMedia?.(project.id)}
        </li>;
      })}</ol>
    </section>}

    {(experience.length > 0 || skills.length > 0 || education.length > 0) && <div className="tpl-index-details">
      {experience.length > 0 && <section id="index-experience" className="tpl-index-section">
        <div className="tpl-index-heading"><h4>Experience</h4></div>
        <ul className="tpl-index-timeline">{experience.map((entry, index) => <li key={index}>
          <span>{period(entry)}</span>
          <div>
            <strong>{entry.name}{entry.organization?.trim() ? ` · ${entry.organization}` : ''}</strong>
            {entry.description?.trim() && <p>{entry.description}</p>}
          </div>
        </li>)}</ul>
      </section>}
      {(skills.length > 0 || education.length > 0) && <div className="tpl-index-aside">
        {skills.length > 0 && <section className="tpl-index-section">
          <div className="tpl-index-heading"><h4>Skills</h4></div>
          <p className="tpl-index-skills">{skills.map(skill => skill.name).join(', ')}</p>
        </section>}
        {education.length > 0 && <section className="tpl-index-section">
          <div className="tpl-index-heading"><h4>Education</h4></div>
          <ul className="tpl-index-education">{education.map((entry, index) => <li key={index}>
            {entry.name}{entry.organization?.trim() ? ` · ${entry.organization}` : ''}
            {period(entry) && <span> ({period(entry)})</span>}
          </li>)}</ul>
        </section>}
      </div>}
    </div>}

    {email && <footer className="tpl-index-footer">
      <p>Have something in mind? <a href={`mailto:${encodeURIComponent(email)}`}>{email}</a></p>
    </footer>}
    <LiveFolioCredit />
  </article>;
}

// --------------------------------------------------------------- Showcase

export function ShowcasePortfolio({ content, portrait, projectMedia, projectAction }: LayoutProps) {
  const { name, title, about, email, portraitUrl, links, projects, experience, education, skills } = portfolioParts(content);
  return <article className="tpl tpl-showcase">
    <header className="tpl-showcase-top">
      <div className="tpl-showcase-identity">
        <div className="tpl-showcase-avatar"><Portrait portrait={portrait} url={portraitUrl} name={name} /></div>
        <div>
          <h3>{name}</h3>
          {title && <p>{title}</p>}
        </div>
      </div>
      {(links.length > 0 || email) && <nav className="tpl-showcase-links" aria-label="Contact links">
        {links.map(([label, url]) => <a key={label} href={url}>{label}</a>)}
        {email && <a className="tpl-showcase-primary" href={`mailto:${encodeURIComponent(email)}`}>Email me</a>}
      </nav>}
    </header>
    {about && <p className="tpl-showcase-statement">{about}</p>}

    {projects.length > 0 && <section className="tpl-showcase-work" aria-labelledby="showcase-work">
      <h4 id="showcase-work">Work</h4>
      <ul className="tpl-showcase-grid">{projects.map((project, index) => {
        const repo = webUrl(project.repositoryUrl);
        return <li key={project.id} className={index === 0 ? 'tpl-showcase-featured' : undefined}>
          <div className="tpl-showcase-media" data-tone={index % 4}>
            <ProjectVisual project={project} />
            {project.kind === 'live' && <span className="tpl-showcase-badge">Live demo</span>}
          </div>
          <div className="tpl-showcase-copy">
            <h5>{project.name}</h5>
            {project.description?.trim() && <p>{project.description}</p>}
            <DemoToggle project={project} />
          </div>
          <div className="tpl-showcase-actions">
            {projectAction?.(project)}
            {repo && <a className="tpl-showcase-code" href={repo}>Code</a>}
            <SiteLink project={project} className="tpl-showcase-code" />
          </div>
          {projectMedia?.(project.id)}
        </li>;
      })}</ul>
    </section>}

    {(experience.length > 0 || skills.length > 0 || education.length > 0) && <div className="tpl-showcase-details">
      {experience.length > 0 && <section className="tpl-showcase-card">
        <h4>Experience</h4>
        <ul>{experience.map((entry, index) => <li key={index}>
          <div>
            <strong>{entry.name}{entry.organization?.trim() ? `, ${entry.organization}` : ''}</strong>
            {entry.description?.trim() && <p>{entry.description}</p>}
          </div>
          {period(entry) && <span>{period(entry)}</span>}
        </li>)}</ul>
      </section>}
      {(skills.length > 0 || education.length > 0) && <section className="tpl-showcase-card">
        <h4>{skills.length > 0 && education.length > 0 ? 'Skills and education' : skills.length > 0 ? 'Skills' : 'Education'}</h4>
        {skills.length > 0 && <ul className="tpl-showcase-skills">{skills.map((skill, index) => <li key={index}>{skill.name}</li>)}</ul>}
        {education.map((entry, index) => <p key={index} className="tpl-showcase-education">
          {entry.name}{entry.organization?.trim() ? `, ${entry.organization}` : ''}{period(entry) ? ` (${period(entry)})` : ''}
        </p>)}
      </section>}
    </div>}
    <LiveFolioCredit />
  </article>;
}

// ---------------------------------------------------------------- Console

export function ConsolePortfolio({ content, portrait, projectMedia, projectAction }: LayoutProps) {
  const { name, title, about, email, portraitUrl, links, projects, experience, education, skills } = portfolioParts(content);
  const handle = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'portfolio';
  const live = liveCount(projects);
  // Written like a small JSON file, one list per line.
  const stackLines = [
    skills.length > 0 && ['skills', skills.map(skill => skill.name)],
    education.length > 0 && ['education', education.map(entry => [entry.name, entry.organization?.trim()].filter(Boolean).join(', '))],
  ].filter((line): line is [string, string[]] => Boolean(line))
    .map(([key, values]) => `  "${key}": ${JSON.stringify(values).replace(/","/g, '", "')}`);
  const stack = stackLines.length ? ['{', stackLines.join(',\n'), '}'].join('\n') : '{}';
  return <article className="tpl tpl-console">
    <nav className="tpl-console-nav" aria-label="Portfolio sections">
      <span>~/<strong>{handle}</strong></span>
      <div>
        {projects.length > 0 && <a href="#console-work">./work</a>}
        {experience.length > 0 && <a href="#console-log">./experience</a>}
        {links.map(([label, url]) => <a key={label} href={url}>{label.toLowerCase()} ↗</a>)}
        {email && <a className="tpl-console-accent" href={`mailto:${encodeURIComponent(email)}`}>mail →</a>}
      </div>
    </nav>
    <header className="tpl-console-hero">
      <div className="tpl-console-identity">
        {(portrait || portraitUrl) && <div className="tpl-console-portrait"><Portrait portrait={portrait} url={portraitUrl} name={name} /></div>}
        <p className="tpl-console-prompt"><span aria-hidden="true">$</span> whoami</p>
        <h3 className="tpl-console-name">{name}<span className="tpl-console-cursor" aria-hidden="true">_</span></h3>
        {title && <p className="tpl-console-title">{title}</p>}
      </div>
      {about && <p className="tpl-console-about">{about}</p>}
    </header>

    {projects.length > 0 && <section id="console-work" className="tpl-console-section">
      <div className="tpl-console-heading">
        <h4><span aria-hidden="true">$</span> ls ./work</h4>
        <span>{live > 0 ? `${live} live` : ''}{live > 0 && projects.length > live ? ' · ' : ''}{projects.length > live ? `${projects.length - live} more` : ''}</span>
      </div>
      <ul className="tpl-console-projects">{projects.map(project => {
        const repo = webUrl(project.repositoryUrl);
        const video = projectVideo(project);
        const screenshot = mediaUrl(project.screenshotUrl);
        return <li key={project.id}>
          <span className="tpl-console-status" data-live={project.kind === 'live'}>
            {project.kind === 'live' ? 'live demo' : video ? '▶ video' : 'project'}
          </span>
          <h5>{project.name}</h5>
          <p>{project.description?.trim()}</p>
          <div className="tpl-console-actions">
            {projectAction?.(project)}
            {repo && <a className="tpl-console-code" href={repo}>src</a>}
            <SiteLink project={project} className="tpl-console-code" />
          </div>
          {(video || screenshot) && <div className="tpl-console-media">
            {screenshot ? <ProjectImage project={project} />
              : <video src={video} controls playsInline preload="metadata" aria-label={`Demo of ${project.name}`} />}
          </div>}
          <DemoToggle project={project} />
          {projectMedia?.(project.id)}
        </li>;
      })}</ul>
    </section>}

    {(experience.length > 0 || stack !== '{}') && <div className="tpl-console-details">
      {experience.length > 0 && <section id="console-log" className="tpl-console-section">
        <div className="tpl-console-heading"><h4><span aria-hidden="true">$</span> git log --career</h4></div>
        <ul className="tpl-console-log">{experience.map((entry, index) => <li key={index}>
          <span>{period(entry)}</span>
          <div>
            <strong>{entry.name}{entry.organization?.trim() ? ` · ${entry.organization}` : ''}</strong>
            {entry.description?.trim() && <p>{entry.description}</p>}
          </div>
        </li>)}</ul>
      </section>}
      {stack !== '{}' && <section className="tpl-console-section">
        <div className="tpl-console-heading"><h4><span aria-hidden="true">$</span> cat stack.json</h4></div>
        <pre className="tpl-console-stack">{stack}</pre>
      </section>}
    </div>}

    {email && <footer className="tpl-console-footer">
      <p><span aria-hidden="true">$</span> echo "let’s talk" → <a href={`mailto:${encodeURIComponent(email)}`}>{email}</a></p>
    </footer>}
    <LiveFolioCredit />
  </article>;
}

// ------------------------------------------------------------------ Bento

export function BentoPortfolio({ content, portrait, projectMedia, projectAction }: LayoutProps) {
  const { name, title, about, email, portraitUrl, links, projects, experience, education, skills } = portfolioParts(content);
  const featured = projects.find(project => project.kind === 'live') ?? projects[0];
  const others = projects.filter(project => project !== featured);
  const latest = experience[0];
  const current = latest && (!latest.end || /present|now|current/i.test(latest.end));
  return <article className="tpl tpl-bento">
    <header className="tpl-bento-tile tpl-bento-identity">
      <div className="tpl-bento-avatar"><Portrait portrait={portrait} url={portraitUrl} name={name} /></div>
      <div className="tpl-bento-intro">
        {title && <p className="tpl-bento-kicker">{title}</p>}
        <h3>{name}</h3>
        {about && <p>{about}</p>}
      </div>
    </header>

    {featured && <article className="tpl-bento-tile tpl-bento-featured">
      <div className="tpl-bento-media">
        <ProjectVisual project={featured} />
        {featured.kind === 'live' && <span className="tpl-bento-badge">Live now</span>}
      </div>
      <div className="tpl-bento-featured-copy">
        <div>
          <h5>{featured.name}</h5>
          {featured.description?.trim() && <p>{featured.description}</p>}
          <DemoToggle project={featured} />
        </div>
        <div className="tpl-bento-actions">
          {projectAction?.(featured)}
          {webUrl(featured.repositoryUrl) && <a className="tpl-bento-code" href={webUrl(featured.repositoryUrl)}>Code</a>}
          <SiteLink project={featured} className="tpl-bento-code" />
        </div>
      </div>
      {projectMedia?.(featured.id)}
    </article>}

    {others.map(project => <article key={project.id} className="tpl-bento-tile tpl-bento-project">
      <div className="tpl-bento-project-top">
        {project.kind === 'live' ? <span className="tpl-bento-live">Live</span> : <span />}
        <span>{webUrl(project.repositoryUrl) && <a href={webUrl(project.repositoryUrl)}>Code ↗</a>}{' '}<SiteLink project={project} /></span>
      </div>
      {(projectVideo(project) || mediaUrl(project.screenshotUrl)) && <div className="tpl-bento-thumb"><ProjectVisual project={project} /></div>}
      <div className="tpl-bento-project-copy">
        <h5>{project.name}</h5>
        {project.description?.trim() && <p>{project.description}</p>}
        <DemoToggle project={project} />
        {projectAction?.(project)}
      </div>
      {projectMedia?.(project.id)}
    </article>)}

    {latest && <div className="tpl-bento-tile tpl-bento-now">
      <span className="tpl-bento-label">{current ? 'Now' : 'Latest role'}</span>
      <div>
        <strong>{latest.name}{latest.organization?.trim() ? ` at ${latest.organization}` : ''}</strong>
        {period(latest) && <span>{period(latest)}</span>}
      </div>
    </div>}

    {email && <a className="tpl-bento-tile tpl-bento-contact" href={`mailto:${encodeURIComponent(email)}`}>
      <span className="tpl-bento-label">Contact</span>
      <strong>Let’s work together →</strong>
    </a>}

    {experience.length > 1 && <section className="tpl-bento-tile tpl-bento-experience">
      <h4 className="tpl-bento-label">Experience</h4>
      <ul>{experience.map((entry, index) => <li key={index}>
        <div>
          <strong>{entry.name}{entry.organization?.trim() ? `, ${entry.organization}` : ''}</strong>
          {entry.description?.trim() && <p>{entry.description}</p>}
        </div>
        {period(entry) && <span>{period(entry)}</span>}
      </li>)}</ul>
    </section>}

    {(skills.length > 0 || education.length > 0) && <section className="tpl-bento-tile tpl-bento-stack">
      <h4 className="tpl-bento-label">{skills.length > 0 ? 'Stack' : 'Education'}</h4>
      {skills.length > 0 && <ul>{skills.map((skill, index) => <li key={index}>{skill.name}</li>)}</ul>}
      {education.map((entry, index) => <p key={index}>
        {entry.name}{entry.organization?.trim() ? `, ${entry.organization}` : ''}
      </p>)}
    </section>}

    {links.length > 0 && <nav className="tpl-bento-tile tpl-bento-links" aria-label="Elsewhere">
      <h4 className="tpl-bento-label">Elsewhere</h4>
      {links.map(([label, url]) => <a key={label} href={url}>{label}<span aria-hidden="true">↗</span></a>)}
    </nav>}
    <LiveFolioCredit />
  </article>;
}
