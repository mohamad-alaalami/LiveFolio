// Each live project has its own page inside the portfolio: <portfolio address>/<slug>.
// Slugs come from project names in published order, so one snapshot always gives the
// same addresses. A repeated name gets -2, -3, ...; a name with no Latin letters or
// digits becomes "project".

type Named = { id: string; name?: string; kind?: string };

export const projectSlugPattern = /^[a-z0-9]+(-[a-z0-9]+)*$/;

export function slugify(name = '') {
  return name.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60).replace(/-+$/, '');
}

export function projectSlugs(projects: Named[] = []) {
  const slugs = new Map<string, string>();
  const used = new Set<string>();
  for (const project of projects) {
    if (project.kind !== 'live' || !project.name?.trim()) continue;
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
