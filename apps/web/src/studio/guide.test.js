import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { createServer } from 'vite';

const vite = await createServer({
  server: { middlewareMode: true, watch: null, ws: false },
  appType: 'custom',
});
after(() => vite.close());

const { portfolioGuide } = await vite.ssrLoadModule('/src/studio/guide.ts');
const { sectionFromSearch } = await vite.ssrLoadModule('/src/studio/sections.ts');

test('the open editor section is read back from the URL after a reload', () => {
  assert.equal(sectionFromSearch('?section=projects'), 'Projects');
  assert.equal(sectionFromSearch('?section=SKILLS'), 'Skills');
  assert.equal(sectionFromSearch('?section=unknown'), 'Template');
  assert.equal(sectionFromSearch(''), 'Template');
});

const complete = {
  draft: {
    name: 'Sam Example', title: 'Software engineer', email: 'sam@example.test',
    about: 'I build calm, reliable web applications for small teams. I care about accessible interfaces, fast APIs, and the details that make software trustworthy.',
  },
  hasPortrait: true,
  skills: [{ name: 'Python' }, { name: 'React' }, { name: 'PostgreSQL' }],
  projects: [{ name: 'Orbit', kind: 'regular', hasImage: true }],
};

test('a complete draft has no suggestions', () => {
  const guide = portfolioGuide(complete);
  assert.equal(guide.done, guide.total);
  assert.deepEqual(guide.suggestions, []);
});

test('an empty draft points at the identity first', () => {
  const guide = portfolioGuide({ draft: {}, hasPortrait: false, skills: [], projects: [] });
  assert.equal(guide.done, 0);
  assert.equal(guide.suggestions[0].section, 'Profile');
  assert.ok(guide.suggestions.some(item => item.title === 'Write a short bio'));
  assert.ok(guide.suggestions.some(item => item.title === 'Add your first project'));
});

test('checks that depend on loading data are left out until it arrives', () => {
  const guide = portfolioGuide({ draft: complete.draft, hasPortrait: true });
  assert.equal(guide.total, 4);
  assert.equal(guide.done, 4);
});

test('projects without media and undeployed live projects are named', () => {
  const guide = portfolioGuide({
    ...complete,
    projects: [{ name: 'Orbit', kind: 'regular', hasImage: true }, { name: 'Weather app', kind: 'live' }],
  });
  assert.deepEqual(guide.suggestions.map(item => item.title), ['Show Weather app', 'Deploy Weather app']);
});

test('deploying a live project completes its check instead of removing it', () => {
  const projects = [{ name: 'Weather app', kind: 'live', hasVideo: true }];
  const before = portfolioGuide({ ...complete, projects });
  const after = portfolioGuide({ ...complete, projects: [{ ...projects[0], hasDeployment: true }] });
  assert.equal(after.total, before.total);
  assert.equal(after.done, before.done + 1);
});

test('a short bio asks for more rather than a new one', () => {
  const guide = portfolioGuide({ ...complete, draft: { ...complete.draft, about: 'I build things.' } });
  assert.deepEqual(guide.suggestions.map(item => item.title), ['Expand your bio']);
});
