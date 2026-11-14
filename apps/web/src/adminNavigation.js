export const adminSections = [
  ['overview', 'Overview'],
  ['users', 'Users'],
  ['deployments', 'Deployments'],
  ['containers', 'Containers'],
  ['monitoring', 'Monitoring'],
  ['settings', 'Settings'],
];

export function adminSection(path) {
  const match = /^\/admin(?:\/(.*))?$/.exec(path.replace(/\/$/, ''));
  if (!match) return null;
  const section = match[1] || 'overview';
  return adminSections.some(([key]) => key === section) ? section : 'unknown';
}

export function adminPath(section) {
  return section === 'overview' ? '/admin' : '/admin/' + section;
}
