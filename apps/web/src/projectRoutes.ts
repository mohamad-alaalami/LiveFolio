// Each live project, and each project with a demo video, has its own page inside the
// portfolio: <portfolio address>/<slug>. Videos play there, never on the main page.
// Slugs come from project names in published order (live projects first, so their
// addresses never move), so one snapshot always gives the same addresses. A repeated
// name gets -2, -3, ...; a name with no Latin letters or digits becomes "project".
import { mediaUrl } from './portfolioContent';

type Named = { id: string; name?: string; kind?: string; videoUrl?: string | null; hasVideo?: boolean };

// Published content carries videoUrl; the editor's draft projects carry hasVideo.
export const hasDemoVideo = (project: Named) => Boolean(project.hasVideo || mediaUrl(project.videoUrl));

export const projectSlugPattern = /^[a-z0-9]+(-[a-z0-9]+)*$/;

export function slugify(name = '') {
  return name.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60).replace(/-+$/, '');
}

export function projectSlugs(projects: Named[] = []) {
  const slugs = new Map<string, string>();
  const used = new Set<string>();
  const live = projects.filter(project => project.kind === 'live');
  const videos = projects.filter(project => project.kind !== 'live' && hasDemoVideo(project));
  for (const project of [...live, ...videos]) {
    if (!project.name?.trim()) continue;
    const base = slugify(project.name) || 'project';
    let slug = base;
    for (let suffix = 2; used.has(slug); suffix++) slug = `${base}-${suffix}`;
    used.add(slug);
    slugs.set(project.id, slug);
  }
  return slugs;
}

export function projectForSlug<T extends Named>(projects: T[] = [], slug: string) {
  const slugs = projectSlugs(projects);
  return projects.find(project => slugs.get(project.id) === slug);
}
