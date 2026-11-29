import assert from 'node:assert/strict';
import { realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import { after, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createServer } from 'vite';

// Load React from its canonical path, the one Vite resolves the components' React to.
// A plain import follows the shell's spelling of the path, and on Windows a "c:" versus
// "C:" drive letter loads a second React, so hooks fail with "Invalid hook call".
const here = realpathSync.native(fileURLToPath(new URL('.', import.meta.url)));
const require = createRequire(pathToFileURL(here + '/').href);
const { createElement } = require('react');
const { renderToStaticMarkup } = require('react-dom/server');

const vite = await createServer({
  server: { middlewareMode: true, watch: null, ws: false },
  appType: 'custom',
});
after(() => vite.close());

const { App } = await vite.ssrLoadModule('/src/Landing.tsx');
const markup = renderToStaticMarkup(createElement(App));

test('AI video plan offers labelled edits and enforces the filming limit', async () => {
  const { VideoPlanEditor } = await vite.ssrLoadModule('/src/AiDemoVideo.tsx');
  const plan = { language: 'en-US', steps: [{ action: 'type', target: { role: 'textbox', name: 'Title' }, value: 'Demo task', narration: 'Add a task.' }] };
  const html = renderToStaticMarkup(createElement(VideoPlanEditor, { plan, change() {}, film() {}, remaining: 0 }));
  assert.match(html, /Narration for step 1/);
  assert.match(html, /Text to type for step 1/);
  assert.match(html, /Move step 1 up/);
  assert.match(html, /Delete step 1/);
  assert.match(html, /disabled=""[^>]*>Film it \(0 of 3 left today\)/);
  assert.match(html, /Estimated length/);
});

test('AI video result explains skipped steps and supports review before accepting', async () => {
  const { VideoResult } = await vite.ssrLoadModule('/src/AiDemoVideo.tsx');
  const html = renderToStaticMarkup(createElement(VideoResult, {
    job: { state: 'READY', result: { videoUrl: 'https://example.test/draft.mp4', skipped: [{ index: 2, reason: "Couldn't find Add task." }] } },
    accept() {}, discard() {}, edit() {},
  }));
  assert.match(html, /controls=""/);
  assert.match(html, /Skipped steps/);
  assert.match(html, /Step 3:/);
  assert.match(html, /Use as demo video/);
  assert.match(html, /Film again/);
  assert.match(html, /Discard/);
});

test('AI video failure never offers acceptance without a video', async () => {
  const { VideoResult } = await vite.ssrLoadModule('/src/AiDemoVideo.tsx');
  const html = renderToStaticMarkup(createElement(VideoResult, {
    job: { state: 'FAILED', error: 'More than half the steps failed.' }, accept() {}, discard() {}, edit() {},
  }));
  assert.match(html, /No video made/);
  assert.match(html, /Edit the plan/);
  assert.doesNotMatch(html, /Use as demo video|<video/);
});

test('AI video progress ticks finished stages and names the current one', async () => {
  const { VideoProgress } = await vite.ssrLoadModule('/src/AiDemoVideo.tsx');
  const html = renderToStaticMarkup(createElement(VideoProgress, {
    job: { kind: 'film', state: 'RUNNING', progress: { label: 'Filming step 2 of 5', step: 2, total: 5 } },
  }));
  assert.match(html, /role="status" aria-live="polite"/);
  assert.match(html, /data-state="done">Starting the demo<\/li><li data-state="done">Recording the voice<\/li>/);
  assert.match(html, /data-state="current" aria-current="step">Filming step 2 of 5<\/li><li data-state="todo">Putting it together/);
});

test('public landing renders without an account or API response', () => {
  assert.match(markup, /Build a portfolio that brings your work to life/);
});

test('the three example portfolios are videos the visitor can replay', () => {
  for (const [person, label] of [['joe', 'Joe Haidar'], ['omar', 'Omar Khoury'], ['rami', 'Rami Saad']]) {
    assert.match(markup, new RegExp(`<button type="button" class="lf-demo"[^>]*aria-label="Video: ${label}’s portfolio`));
    assert.match(markup, new RegExp(`poster="/landing/${person}\\.jpg"`));
    assert.match(markup, new RegExp(`<video src="/landing/${person}\.mp4"`));
  }
  // Muted and inline, or phones refuse to start it; it loads only when it comes into view.
  assert.equal(markup.match(/<video src="[^"]+" muted="" playsinline="" preload="none"/gi)?.length, 3);
  assert.doesNotMatch(markup, /Maya Chen|Alex Rivera/);
});

test('section links point to available targets', () => {
  for (const fragment of markup.matchAll(/href="#([^"]+)"/g)) {
    assert.ok(markup.includes(`id="${fragment[1]}"`), fragment[1]);
  }
  assert.match(markup, /href="#examples"/);
  assert.match(markup, /href="#how-it-works"/);
});

test('account entry is available and does not request credentials', () => {
  assert.match(markup, /<button[^>]*>Log in<\/button>/);
  assert.match(markup, /<button[^>]*>Start now<\/button>/);
  assert.match(markup, /<button[^>]*>Reset password<\/button>/);
  assert.doesNotMatch(markup, /<input\b/);
});

test('signed-in entry shows loading before the portfolio is known', async () => {
  const { PortfolioEntry } = await vite.ssrLoadModule('/src/PortfolioEntry.tsx');
  const entry = renderToStaticMarkup(createElement(PortfolioEntry, { accessToken: 'test-token' }));
  assert.match(entry, /Loading your portfolio/);
  assert.doesNotMatch(entry, /Portfolio preview/);
});

test('builder exposes every editor section and starts with an empty preview', async () => {
  const { PortfolioBuilder } = await vite.ssrLoadModule('/src/PortfolioBuilder.tsx');
  const builder = renderToStaticMarkup(createElement(PortfolioBuilder, { subdomain: 'my-work' }));
  for (const section of ['Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template']) {
    assert.match(builder, new RegExp(`<button[^>]*>${section}</button>`));
  }
  assert.match(builder, /aria-pressed="true" aria-expanded="true">Template/);
  assert.match(builder, /Show filled example/);
  assert.match(builder, /id="portfolio-preview"/);
  assert.match(builder, /data-empty="true"/);
  assert.doesNotMatch(builder, /Developer portfolio|Add a name and bio/);
});

test('template choices show section placement and the selected layout', async () => {
  const { TemplateSection } = await vite.ssrLoadModule('/src/PortfolioBuilder.tsx');
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const choices = renderToStaticMarkup(createElement(TemplateSection, { selected: 'console', onSelect: () => {} }));
  for (const label of ['Identity', 'Projects', 'Experience', 'Education · Skills']) {
    assert.match(choices, new RegExp(label));
  }
  assert.match(choices, /data-template="console" aria-pressed="true"/);
  assert.doesNotMatch(choices, /data-template="(classic|split|spotlight)"/);
  assert.match(renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: { template: 'console', name: 'Sam' },
  })), /class="tpl tpl-console"/);
  const boldChoices = renderToStaticMarkup(createElement(TemplateSection, { selected: 'bold', onSelect: () => {} }));
  assert.match(boldChoices, /data-template="bold" aria-pressed="true"/);
  const bold = renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: { template: 'bold', name: 'Sam', title: 'Developer',
      projects: [{ id: 'one', name: 'Orbit', repositoryUrl: 'javascript:alert(1)' }] },
  }));
  assert.match(bold, /portfolio-template--bold/);
  assert.match(bold, /Orbit/);
  assert.doesNotMatch(bold, /javascript:/);
});

test('portfolio template renders all populated sections with text and media', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const populated = renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: {
      name: 'Sam Example', title: 'Software Engineer', about: 'I build web apps.',
      portraitUrl: 'https://media.example.test/portrait.png', email: 'sam@example.test',
      github: 'https://github.com/example',
      education: [{ name: 'Computer Science', organization: 'AUB' }],
      experience: [{ name: 'Developer', organization: 'Studio' }],
      skills: [{ name: 'Python' }],
      projects: [{
        id: 'project-1', name: 'Orbit', description: 'A release tracker.',
        repositoryUrl: 'https://github.com/example/orbit',
        screenshotUrl: 'https://media.example.test/orbit.png',
        videoUrl: 'https://media.example.test/orbit.mp4',
      }],
    },
  }));
  assert.match(populated, /class="tpl tpl-index"/, 'a portfolio without a template shows Index');
  for (const label of ['Selected work', 'Experience', 'Education', 'Skills']) {
    assert.match(populated, new RegExp(`<h4>${label}</h4>`));
  }
  assert.ok(populated.indexOf('<h4>Selected work</h4>') < populated.indexOf('<h4>Experience</h4>'));
  for (const value of ['Sam Example', 'Software Engineer', 'I build web apps.', 'Computer Science', 'Python', 'Orbit', 'orbit.png', 'portrait.png']) {
    assert.ok(populated.includes(value), value);
  }
  // With both, the photo fills the slot; the video plays only on the project's own page.
  assert.doesNotMatch(populated, /Watch demo|<video|orbit\.mp4/);
  assert.match(populated, /alt="Portrait of Sam Example"/);
  assert.match(populated, /mailto:sam%40example.test/);
});

test('template hides empty sections and omits unsafe links', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const empty = renderToStaticMarkup(createElement(PortfolioTemplate, {
    content: {
      about: '   ', education: [{ name: ' ' }], experience: [], skills: [],
      projects: [{ id: 'empty', name: ' ' }], github: 'javascript:alert(1)',
    },
  }));
  assert.doesNotMatch(empty, /<h4>|<ul|javascript:/);
});

test('public URLs resolve the local label or the configured subdomain', async () => {
  const { publishedLabel } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  assert.equal(publishedLabel('/p/hasan', '127.0.0.1'), 'hasan');
  assert.equal(publishedLabel('/p/other', 'hasan.example.com', 'example.com'), 'hasan');
  assert.equal(publishedLabel('/', 'example.com', 'example.com'), null);
  assert.equal(publishedLabel('/', 'hasan.example.com.attacker.test', 'example.com'), null);
});

test('public routes isolate host labels and reject invalid addresses', async () => {
  const { publishedLabel, PublicPortfolio } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  assert.equal(publishedLabel('/', 'Hasan.Example.com.', 'example.com'), 'hasan');
  assert.equal(publishedLabel('/', 'malek.example.com', 'example.com'), 'malek');
  assert.equal(publishedLabel('/', 'nested.hasan.example.com', 'example.com'), '');
  assert.equal(publishedLabel('/p/', 'example.com', 'example.com'), '');
  assert.equal(publishedLabel('/p/hasan/', 'localhost'), 'hasan');
  const markup = renderToStaticMarkup(createElement(PublicPortfolio, { label: '' }));
  assert.match(markup, /This portfolio is unavailable/);
  assert.doesNotMatch(markup, /Loading portfolio|Log in/);
});

test('a project page address names the portfolio and one of its projects', async () => {
  const { publishedRoute } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  assert.deepEqual(publishedRoute('/weather-app', 'hasan.example.com', 'example.com'), { label: 'hasan', project: 'weather-app' });
  assert.deepEqual(publishedRoute('/', 'hasan.example.com', 'example.com'), { label: 'hasan', project: null });
  assert.deepEqual(publishedRoute('/p/hasan/weather-app/', 'localhost'), { label: 'hasan', project: 'weather-app' });
  assert.deepEqual(publishedRoute('/p/hasan', 'localhost'), { label: 'hasan', project: null });
  assert.equal(publishedRoute('/weather-app', 'example.com', 'example.com'), null);
});

test('project slugs come from names, stay unique, and only live or video projects get one', async () => {
  const { projectSlugs, projectForSlug } = await vite.ssrLoadModule('/src/projectRoutes.ts');
  const projects = [
    { id: 'a', kind: 'live', name: 'Weather App' },
    { id: 'b', kind: 'live', name: 'weather app!' },
    { id: 'c', kind: 'regular', name: 'Weather App' },
    { id: 'd', kind: 'live', name: 'Café Crème' },
    { id: 'e', kind: 'live', name: 'تطبيق' },
    { id: 'f', kind: 'live', name: '  ' },
    { id: 'g', kind: 'regular', name: 'Weather App', videoUrl: '/published/sam/media/g.mp4' },
    { id: 'h', kind: 'regular', name: 'Sketches', hasVideo: true },
    { id: 'i', kind: 'regular', name: 'Unsafe', videoUrl: 'javascript:alert(1)' },
  ];
  // Live projects are numbered first, so adding a video never moves a live project's address.
  assert.deepEqual([...projectSlugs(projects)], [['a', 'weather-app'], ['b', 'weather-app-2'], ['d', 'cafe-creme'], ['e', 'project'],
    ['g', 'weather-app-3'], ['h', 'sketches']]);
  assert.equal(projectForSlug(projects, 'weather-app-2')?.id, 'b');
  assert.equal(projectForSlug(projects, 'missing'), undefined);
});

test('the published page links each live project to its own page and shows no demos', async () => {
  const { PublishedPortfolioContent } = await vite.ssrLoadModule('/src/PublicPortfolio.tsx');
  const markup = renderToStaticMarkup(createElement(PublishedPortfolioContent, {
    label: 'sam', refresh: () => {},
    content: {
      name: 'Sam', about: 'Developer', experience: [{ name: 'Engineer' }],
      projects: [
        { id: 'live-1', kind: 'live', name: 'Calculator', description: 'Add numbers', canLaunch: true, videoUrl: '/published/sam/media/a.mp4' },
        { id: 'live-2', kind: 'live', name: 'Planner', canLaunch: false },
        { id: 'regular-1', kind: 'regular', name: 'Design study', videoUrl: '/published/sam/media/b.mp4' },
      ],
    },
  }));
  assert.match(markup, /<a class="public-demo-jump" href="\/p\/sam\/calculator"[^>]*>View live demo/);
  assert.match(markup, /<a class="public-demo-jump" href="\/p\/sam\/planner"[^>]*>View live demo/);
  assert.match(markup, /<a class="public-demo-jump" href="\/p\/sam\/design-study" aria-label="Watch the demo video of Design study">▶ Watch demo video/);
  assert.equal(markup.match(/public-demo-jump/g)?.length, 3);
  assert.doesNotMatch(markup, /Live demos|<iframe|Launch/);
  assert.doesNotMatch(markup, /a\.mp4/, 'a live project video is its fallback, shown on its page');
  assert.match(markup, /<video class="tpl-video-poster" src="\/published\/sam\/media\/b.mp4#t=0.1" muted="" playsInline="" preload="metadata" tabindex="-1" aria-hidden="true">/,
    'without a photo, the video’s first frame is a still');
  assert.doesNotMatch(markup, /controls/, 'no video plays on the main page');
  assert.equal(markup.match(/Add numbers/g)?.length, 1);
});

const fakePreview = { launch: async () => ({}), heartbeat: async () => {}, check: async () => ({}), release: () => {} };
async function projectPage(project, configuration, extra = {}) {
  const { PublicProjectPage } = await vite.ssrLoadModule('/src/ProjectPage.tsx');
  return renderToStaticMarkup(createElement(PublicProjectPage, {
    project, label: 'sam', configuration, preview: fakePreview, onRetrySettings: () => {},
    content: { name: 'Sam Example', projects: project ? [project] : [] },
    back: { key: 'portfolio', label: 'Back to portfolio', href: '/p/sam' },
    others: [{ key: 'x', label: 'Planner', href: '/p/sam/planner' }],
    ...extra,
  }));
}
const live = { id: 'weather', kind: 'live', name: 'Weather app', description: 'Forecasts', canLaunch: true,
  repositoryUrl: 'https://github.com/sam/weather' };

test('a project page has the bar: back, identity, GitHub and its status', async () => {
  const view = await projectPage(live, { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(view, /<main id="main" class="project-page" data-theme="light" aria-label="Weather app · Sam Example">/);
  assert.match(view, /href="\/p\/sam"[^>]*>.*Back to portfolio/);
  assert.match(view, /href="https:\/\/github.com\/sam\/weather" target="_blank" rel="noopener noreferrer"/);
  assert.doesNotMatch(view, /Hide header|Show header/);
});

test('the start setting decides whether a project starts or waits for Launch', async () => {
  const manual = await projectPage(live, { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(manual, />Launch live demo</);
  assert.doesNotMatch(manual, /Demo login/);
  const withLogin = await projectPage({ ...live, demoUsername: 'demo@example.com', demoPassword: 'try-it' },
    { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(withLogin, /aria-label="Demo login"[\s\S]*demo@example.com[\s\S]*try-it/);
  assert.match(manual, /role="status">Ready to launch/);
  assert.doesNotMatch(manual, /progressbar/);
  const automatic = await projectPage(live, { activationMode: 'PREWARM_ALL', autoStartProjectIds: ['weather'] });
  assert.match(automatic, /role="progressbar" aria-label="Starting Weather app" aria-valuemin="0" aria-valuemax="100" aria-valuenow="\d+"/);
  assert.match(automatic, /Reserving a server/);
  assert.match(automatic, /Starting the app/);
  assert.match(automatic, /Making sure it responds/);
  assert.doesNotMatch(automatic, /Launch live demo/);
});

test('while starting, the demo video plays and the interactive demo waits for the visitor', async () => {
  const view = await projectPage({ ...live, videoUrl: '/published/sam/media/demo.mp4' },
    { activationMode: 'PREWARM_ALL', autoStartProjectIds: ['weather'] });
  assert.match(view, /<video src="\/published\/sam\/media\/demo.mp4" controls=""/);
  assert.match(view, /The interactive demo is starting/);
  assert.match(view, />Show progress</);
  assert.doesNotMatch(view, /progressbar/);
  const idle = await projectPage({ ...live, videoUrl: '/published/sam/media/demo.mp4' }, { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(idle, />Launch live demo<[\s\S]*>Watch demo video</);
});

test('a regular project’s page plays its demo video, with no live demo', async () => {
  const view = await projectPage({ id: 'study', kind: 'regular', name: 'Design study', videoUrl: '/published/sam/media/b.mp4' },
    { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(view, /<video src="\/published\/sam\/media\/b.mp4" controls=""[^>]*aria-label="Recorded demo of Design study"/);
  assert.match(view, /role="status">Demo video/);
  assert.doesNotMatch(view, /Launch live demo|live demo isn/);
});

test('a demo that cannot run shows its video, or a page that still helps', async () => {
  const preparing = await projectPage({ ...live, canLaunch: false }, { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(preparing, /This live demo isn’t available right now/);
  assert.match(preparing, /Forecasts/);
  assert.match(preparing, /More from Sam Example/);
  assert.match(preparing, /href="\/p\/sam\/planner"/);
  assert.match(preparing, /View the code/);
  assert.doesNotMatch(preparing, /<video|Launch live demo/);

  const paused = await projectPage(live, { activationMode: 'DISABLED', autoStartProjectIds: [] });
  assert.match(paused, /Live demos are paused/);

  const recorded = await projectPage({ ...live, canLaunch: false, videoUrl: '/published/sam/media/demo.mp4' },
    { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(recorded, /<video src="\/published\/sam\/media\/demo.mp4" controls="" playsInline="" preload="metadata" aria-label="Recorded demo of Weather app"/);
  assert.match(recorded, /Here’s a recorded demo instead/);
  assert.match(recorded, /role="status">Recorded demo/);
  assert.match(recorded, />Full screen</);

  const unsafe = await projectPage({ ...live, canLaunch: false, videoUrl: 'javascript:alert(1)' },
    { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.doesNotMatch(unsafe, /javascript:|<video/);

  const settings = await projectPage(live, undefined, { configurationError: true });
  assert.match(settings, /We couldn’t check this demo/);
  assert.match(settings, />Try again</);
});

test('an unknown project address explains itself and offers a way back', async () => {
  const view = await projectPage(undefined, { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.match(view, /This project isn’t here/);
  assert.match(view, /Back to portfolio/);
  assert.match(view, /href="\/p\/sam\/planner"/);
});

test('the bold template gives the project page the dark theme', async () => {
  const { PublicProjectPage } = await vite.ssrLoadModule('/src/ProjectPage.tsx');
  const view = renderToStaticMarkup(createElement(PublicProjectPage, {
    project: live, label: 'sam', configuration: { activationMode: 'MANUAL', autoStartProjectIds: [] },
    preview: fakePreview, onRetrySettings: () => {}, content: { name: 'Sam', template: 'bold', projects: [live] },
    back: { key: 'portfolio', label: 'Back', href: '/p/sam' }, others: [],
  }));
  assert.match(view, /data-theme="dark"/);
});

test('the template list matches the templates the API accepts, and retired ones show as Classic', async () => {
  const { templateChoices, templateId, darkTemplate } = await vite.ssrLoadModule('/src/templates.ts');
  const { readFile } = await import('node:fs/promises');
  for (const file of ['../api/personal_draft.py', '../api/portfolio_entry.py']) {
    const source = await readFile(new URL(file, new URL('../', import.meta.url)), 'utf8');
    const accepted = source.match(/template: Literal\[([^\]]+)\]/)[1].match(/"([a-z]+)"/g).map(value => value.slice(1, -1));
    assert.deepEqual([...accepted].sort(), templateChoices.map(choice => choice.id).sort(), file);
  }
  for (const retired of ['spotlight', 'classic', 'split', undefined]) assert.equal(templateId(retired), 'index');
  assert.equal(templateId('console'), 'console');
  assert.equal(darkTemplate('console'), true);
  assert.equal(darkTemplate('index'), false);
});

const richContent = {
  name: 'Maya Chen', title: 'Full-stack developer', email: 'maya@example.com', about: 'I build tools.',
  github: 'https://github.com/maya', linkedin: 'javascript:alert(1)', portraitUrl: '/published/maya/media/p.jpg',
  projects: [
    { id: 'orbit', kind: 'live', canLaunch: true, name: 'Orbit', description: 'Planning workspace', repositoryUrl: 'https://github.com/maya/orbit', videoUrl: '/published/maya/media/fallback.mp4' },
    { id: 'notes', kind: 'regular', name: 'Fieldnotes', description: 'Notes app', videoUrl: '/published/maya/media/notes.mp4', screenshotUrl: 'javascript:alert(1)' },
  ],
  experience: [{ name: 'Software engineer', organization: 'Northstar', start: '2023', end: 'Present', description: 'Built APIs.' }],
  education: [{ name: 'Computer Science', organization: 'University of Toronto' }],
  skills: [{ name: 'React' }, { name: 'AWS' }],
};

test('each new template shows the owner, their work and the live demo action', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  for (const template of ['index', 'showcase', 'console', 'bento']) {
    const markup = renderToStaticMarkup(createElement(PortfolioTemplate, {
      content: { ...richContent, template },
      projectAction: project => project.kind === 'live' && createElement('a', { className: 'public-demo-jump', href: '/p/maya/orbit' }, 'View live demo'),
    }));
    assert.match(markup, new RegExp(`class="tpl tpl-${template}"`), template);
    for (const text of ['Maya Chen', 'Orbit', 'Fieldnotes', 'Software engineer', 'React', 'Computer Science', 'href="mailto:maya%40example.com"']) {
      assert.ok(markup.includes(text), `${template} shows ${text}`);
    }
    assert.equal(markup.match(/View live demo/g)?.length, 1, `${template}: one live project, one demo action`);
    assert.match(markup, /href="https:\/\/github.com\/maya\/orbit"/, template);
    assert.match(markup, /src="\/published\/maya\/media\/notes.mp4#t=0.1"/, `${template} shows a still of a regular project's video`);
    assert.doesNotMatch(markup, /controls/, `${template}: no video plays on the main page`);
    assert.doesNotMatch(markup, /fallback\.mp4/, `${template}: a live project's video stays on its page`);
    assert.doesNotMatch(markup, /javascript:/, template);
  }
});

test('every template ends with the Made with LiveFolio credit, and demo pages do not', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const { templateChoices } = await vite.ssrLoadModule('/src/templates.ts');
  for (const { id } of templateChoices) {
    for (const content of [{ ...richContent, template: id }, { template: id }]) {
      const markup = renderToStaticMarkup(createElement(PortfolioTemplate, { content }));
      assert.match(markup, /<footer class="lf-credit"><a href="https:\/\/livefolio.site\/\?ref=portfolio"><svg class="lf-brand-mark"[^]*?<span>Made with LiveFolio<\/span><\/a><\/footer><\/article>$/, id);
      assert.equal(markup.match(/Made with LiveFolio/g).length, 1, id);
    }
  }
  const page = await projectPage(live, { activationMode: 'MANUAL', autoStartProjectIds: [] });
  assert.doesNotMatch(page, /Made with LiveFolio/);
});

test('the new templates look finished with very little content', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  for (const template of ['index', 'showcase', 'console', 'bento']) {
    const markup = renderToStaticMarkup(createElement(PortfolioTemplate, {
      content: { template, name: 'Sam Lee', projects: [{ id: 'one', kind: 'live', name: 'Budget app' }] },
    }));
    assert.ok(markup.includes('Sam Lee') && markup.includes('Budget app'), template);
    assert.doesNotMatch(markup, /Experience|Skills|Education|Stack|mailto:|Elsewhere|undefined|null/, template);
  }
});

test('admin routes support direct links and match only the admin path', async () => {
  const { adminPath, adminSection, adminSections } = await vite.ssrLoadModule('/src/adminNavigation.js');
  for (const [key] of adminSections) {
    assert.equal(adminSection(adminPath(key)), key);
    assert.equal(adminSection(adminPath(key) + '/'), key);
  }
  for (const path of ['/', '/administrator', '/p/admin', '//admin']) {
    assert.equal(adminSection(path), null);
  }
  assert.equal(adminSection('/admin/unknown'), 'unknown');
});

test('admin navigation links to all sections and identifies the current page', async () => {
  const { AdminDashboard } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  const nav = renderToStaticMarkup(createElement(AdminDashboard, { section: 'settings', token: 'test' }));
  assert.match(nav, /aria-label="Admin sections"/);
  assert.match(nav, /href="\/admin">Overview/);
  for (const section of ['users', 'deployments', 'containers', 'monitoring']) {
    assert.ok(nav.includes(`href="/admin/${section}"`));
  }
  assert.match(nav, /href="\/admin\/settings" aria-current="page">Settings/);
  assert.match(nav, /Loading preview settings/);
  const missing = renderToStaticMarkup(createElement(AdminDashboard, { section: 'unknown', token: 'test' }));
  assert.match(missing, /Admin page not found/);
});

test('admin overview distinguishes zero from an unavailable runtime count', async () => {
  const { AdminSummary } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  const counts = { users: 9, publishedPortfolios: 3, runningPreviews: null, failedDeployments: 0 };
  const summary = renderToStaticMarkup(createElement(AdminSummary, {
    summary: { ...counts, recentActivity: [{
      id: 'deployment', portfolio: 'sample', project: 'Sample project', state: 'FAILED',
      createdAt: '2026-11-14T12:00:00Z',
    }] },
  }));
  assert.match(summary, /<dt>Users<\/dt><dd>9<\/dd>/);
  assert.match(summary, /<dt>Published portfolios<\/dt><dd>3<\/dd>/);
  assert.match(summary, /<dt>Running previews<\/dt><dd>Unavailable<\/dd>/);
  assert.match(summary, /<dt>Failed deployments<\/dt><dd>0<\/dd>/);
  assert.match(summary, /Sample project/);
  assert.match(summary, /sample · Failed/);
  assert.match(summary, /dateTime="2026-11-14T12:00:00Z"/);
  const empty = renderToStaticMarkup(createElement(AdminSummary, { summary: { ...counts, recentActivity: [] } }));
  assert.match(empty, /No deployments yet/);
});

test('admin container runtime displays zero, elapsed time and unavailable status distinctly', async () => {
  const { formatRuntime } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  assert.equal(formatRuntime(null), 'Unavailable');
  assert.equal(formatRuntime(0), '0s');
  assert.equal(formatRuntime(63), '1m 3s');
  assert.equal(formatRuntime(3660), '1h 1m');
});


test('preview settings show how the mode and soft limit affect automatic starts', async () => {
  const { prewarmCount } = await vite.ssrLoadModule('/src/AdminDashboard.tsx');
  const settings = { prewarmProjectCount: 5, maxRunningContainersPerPortfolio: 3 };
  assert.equal(prewarmCount({ ...settings, activationMode: 'PREWARM_ALL' }), 3);
  assert.equal(prewarmCount({ ...settings, activationMode: 'PREWARM_FIRST_N' }), 3);
  assert.equal(prewarmCount({ ...settings, activationMode: 'PREWARM_FIRST_N', prewarmProjectCount: 1 }), 1);
  assert.equal(prewarmCount({ ...settings, activationMode: 'MANUAL' }), 0);
  assert.equal(prewarmCount({ ...settings, activationMode: 'DISABLED' }), 0);
});

test('a project with a deployed site gets a Visit site link in every template', async () => {
  const { PortfolioTemplate } = await vite.ssrLoadModule('/src/PortfolioTemplate.tsx');
  const { templateChoices } = await vite.ssrLoadModule('/src/templates.ts');
  for (const { id } of templateChoices) {
    const markup = renderToStaticMarkup(createElement(PortfolioTemplate, { content: { template: id, name: 'Sam', projects: [
      { id: 'a', name: 'Orbit', siteUrl: 'https://orbit.example.app' }, { id: 'b', name: 'Notes', siteUrl: 'javascript:alert(1)' },
    ] } }));
    assert.match(markup, /href="https:\/\/orbit.example.app\/?" target="_blank" rel="noopener noreferrer">Visit site/, id);
    assert.doesNotMatch(markup, /javascript:/, id);
  }
});
