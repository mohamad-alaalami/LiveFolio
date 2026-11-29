import type { TemplateId } from './templates';

export type Detail = {
  name: string;
  organization?: string;
  start?: string | null;
  end?: string | null;
  description?: string;
};

export type PortfolioProject = {
  id: string;
  name?: string;
  description?: string;
  repositoryUrl?: string | null;
  screenshotUrl?: string | null;
  imageAlt?: string | null;
  siteUrl?: string | null;
  demoUsername?: string;
  demoPassword?: string;
  videoUrl?: string | null;
  kind?: 'regular' | 'live';
  canLaunch?: boolean;
};

export type PortfolioContent = {
  template?: TemplateId | string;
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
  projects?: PortfolioProject[];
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
  // blob: only ever comes from this page (the studio preview of a private image).
  return value?.startsWith('/api/public/portfolios/') || value?.startsWith('/published/') || value?.startsWith('blob:')
    ? value : webUrl(value);
}

// A live project's video is its fallback demo, shown on the project's own page.
export function projectVideo(project: PortfolioProject) {
  return project.kind === 'live' ? undefined : mediaUrl(project.videoUrl);
}

export function period(entry: Detail) {
  return entry.start ? `${entry.start}${entry.end ? ` – ${entry.end}` : ''}` : entry.end ?? '';
}

// What every template reads, with empty entries dropped.
export function portfolioParts(content: PortfolioContent) {
  const named = <T extends { name?: string }>(items: T[] = []) => items.filter(item => item.name?.trim());
  const email = content.email?.trim();
  return {
    name: content.name?.trim() || 'Your name',
    title: content.title?.trim(),
    about: content.about?.trim(),
    email,
    portraitUrl: mediaUrl(content.portraitUrl),
    links: ([['GitHub', webUrl(content.github)], ['LinkedIn', webUrl(content.linkedin)]] as const)
      .filter((link): link is readonly [string, string] => Boolean(link[1])),
    projects: named(content.projects),
    experience: named(content.experience),
    education: named(content.education),
    skills: named(content.skills),
  };
}
