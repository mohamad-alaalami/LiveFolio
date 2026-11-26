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

// The only place a sign-in may send the browser back to: a known admin page on this site.
// Anything else (other paths, other origins, scheme-relative or backslash tricks) becomes null,
// so a crafted link can never turn the Cognito redirect into an open redirect.
export function safeReturnPath(value) {
  if (typeof value !== 'string' || value.length > 100 || !/^\/[a-z0-9/-]*$/.test(value)) return null;
  if (value === '/dashboard') return value;
  const section = adminSection(value);
  return section && section !== 'unknown' ? adminPath(section) : null;
}
