// The page record.mjs films: a real portfolio template, then (for a live project) the real
// project page components walking through Launch. The script drives it with clicks.
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/bricolage-grotesque/standard.css";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@fontsource-variable/manrope";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/space-grotesk";
import React, { useEffect, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { PortfolioTemplate } from '../src/PortfolioTemplate';
import { DemoNotice, LaunchProgress, ProjectPageFrame } from '../src/ProjectPage';
import { Icon } from '../src/ui/Icon';
import '../src/style.css';
import '../src/project-page.css';
import '../src/design/tokens.css';
import '../src/design/base.css';
import '../src/design/components.css';
import '../src/design/shell.css';
import '../src/design/bold-template.css';
import '../src/design/templates.css';
import { people, type PersonId } from './people';

const params = new URLSearchParams(location.search);
const person = people[(params.get('person') ?? 'joe') as PersonId];
const content = person.content(location.origin);
const live = content.projects?.find(project => project.kind === 'live');

type Scene = 'portfolio' | 'project' | 'starting' | 'live';

function Recording() {
  const [scene, setScene] = useState<Scene>('portfolio');
  const [runtime, setRuntime] = useState('STARTING');

  useEffect(() => {
    document.documentElement.dataset.scene = scene;
    if (scene !== 'starting') return;
    const checking = setTimeout(() => setRuntime('HEALTH_CHECKING'), 1000);
    const ready = setTimeout(() => setScene('live'), 2300);
    return () => { clearTimeout(checking); clearTimeout(ready); };
  }, [scene]);

  if (scene === 'portfolio' || !live) {
    return <main className="shell public-portfolio">
      <PortfolioTemplate content={content} projectMedia={id => person.inline && id === live?.id
        ? <div className="rec-live"><div className="rec-live-bar"><i />Live demo<span>{live.name} · running</span></div>
          <iframe title={live.name} src={person.app} /></div> : null}
        projectAction={project => project.kind !== 'live' ? null
        : <a className="public-demo-jump" href="#" onClick={event => { event.preventDefault(); scrollTo(0, 0); setScene('project'); }}
          aria-label={`View live demo of ${project.name}`}>View live demo<span aria-hidden="true"> →</span></a>} />
    </main>;
  }

  const name = live.name ?? 'Project';
  let status: { text: string; tone: 'live' | 'busy' | 'idle' };
  let stage: ReactNode;
  if (scene === 'project') {
    status = { text: 'Ready to launch', tone: 'idle' };
    stage = <DemoNotice icon="play" title={`Try ${name} live`} actions={<>
      <button type="button" className="button button-primary" onClick={() => setScene('starting')}>
        <Icon name="play" size={14} />Launch live demo</button>
      <a className="button button-outline" href="#"><Icon name="github" size={15} />View the code</a>
    </>}>
      <p>{live.description}</p>
      <p className="demo-notice-hint">It usually starts within a minute.</p>
    </DemoNotice>;
  } else if (scene === 'starting') {
    status = { text: 'Starting…', tone: 'busy' };
    stage = <LaunchProgress state={{ state: runtime }} projectName={name} />;
  } else {
    status = { text: 'Live', tone: 'live' };
    stage = <iframe title={name} src={person.app} />;
  }
  return <ProjectPageFrame template={content.template} projectName={name} portfolioName={content.name ?? ''}
    back={<a className="project-bar-back-link" href="#"><span aria-hidden="true">←</span> Back to portfolio</a>}
    repositoryUrl={live.repositoryUrl} status={status} fullScreen={scene === 'live'}>
    {stage}
  </ProjectPageFrame>;
}

// A drawn pointer: the recording has no system cursor, and the real mouse moves inside the
// live demo's frame where the page cannot see it. record.mjs moves this one in step.
const style = document.createElement('style');
style.textContent = `
  html { scrollbar-width: none; } ::-webkit-scrollbar { display: none; }
  .rec-live { grid-column: 1 / -1; overflow: hidden; border: 1px solid #393635; border-radius: 12px; background: #fff;
    box-shadow: 0 18px 40px -20px rgb(0 0 0 / .7); }
  .rec-live-bar { display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 12px; background: #1f1c1b;
    color: #ece8e4; font: 650 12px "DM Sans Variable", system-ui, sans-serif; }
  .rec-live-bar i { width: 8px; height: 8px; border-radius: 50%; background: #d8f35d; box-shadow: 0 0 0 3px rgb(216 243 93 / .25); }
  .rec-live-bar span { margin-left: auto; color: #8f8a86; font-weight: 500; }
  .rec-live iframe { display: block; width: 100%; height: 440px; border: 0; }
  .rec-cursor { position: fixed; top: 0; left: 0; z-index: 2147483647; pointer-events: none; opacity: 0;
    transition-property: transform, opacity; transition-timing-function: cubic-bezier(.3,.7,.2,1); }
  .rec-cursor svg { display: block; filter: drop-shadow(0 2px 3px rgb(0 0 0 / .35)); }
  .rec-cursor i { position: absolute; top: -14px; left: -14px; width: 28px; height: 28px; border-radius: 50%;
    background: rgb(216 243 93 / .55); transform: scale(0); opacity: 0; }
  .rec-cursor[data-press] i { animation: rec-press 420ms ease-out; }
  @keyframes rec-press { from { transform: scale(.3); opacity: 1; } to { transform: scale(1.4); opacity: 0; } }`;
document.head.append(style);
const cursor = document.createElement('div');
cursor.className = 'rec-cursor';
cursor.innerHTML = '<i></i><svg width="22" height="26" viewBox="0 0 22 26"><path d="M2 2v19l5-4.6 3.4 7.4 3.5-1.6-3.4-7.3H17z" fill="#fff" stroke="#251534" stroke-width="1.8" stroke-linejoin="round"/></svg>';
document.body.append(cursor);
Object.assign(window, {
  recCursor: {
    move(x: number, y: number, ms: number) {
      cursor.style.transitionDuration = `${ms}ms`;
      cursor.style.opacity = '1';
      cursor.style.transform = `translate(${x}px, ${y}px)`;
    },
    press() {
      cursor.removeAttribute('data-press');
      void cursor.offsetWidth;
      cursor.setAttribute('data-press', '');
    },
  },
});

// Chrome's screencast sends a frame only when the page repaints, so still moments and a
// playing <video> would be dropped. This 2px corner, too faint to see, repaints every frame.
const tick = document.createElement('i');
tick.style.cssText = 'position:fixed;top:0;left:0;width:2px;height:2px;z-index:2147483647;pointer-events:none';
let odd = false;
(function repaint() {
  odd = !odd;
  tick.style.background = odd ? 'rgb(128 128 128 / .02)' : 'rgb(128 128 128 / .03)';
  requestAnimationFrame(repaint);
})();
document.body.append(tick);

createRoot(document.getElementById('root')!).render(<Recording />);
