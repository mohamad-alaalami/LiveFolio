// Import from resume: Nova Lite reads a PDF; the owner gets a checklist of what will be
// added (ticked by default, each item editable) and only the ticked items are imported.
// Only empty fields are filled and only new entries are added; existing text is never replaced.
import React, { useState } from 'react';
import { Icon } from './ui/Icon';

export const resumeInputId = 'resume-import-input';

type Timeline = { name: string; organization: string; start: string | null; end: string | null; description: string };
type Project = { name: string; description: string; repositoryUrl: string };
type FieldKey = 'name' | 'title' | 'about' | 'email' | 'github' | 'linkedin';
type Found = Record<FieldKey, string> & {
  experience: Timeline[]; education: Timeline[]; skills: { name: string }[]; projects: Project[];
};
type Plan = { fill: string[]; add: { experience: Timeline[]; education: Timeline[]; skills: { name: string }[]; projects: Project[] } };

type Item =
  | { id: string; kind: 'field'; key: FieldKey; value: string; on: boolean }
  | { id: string; kind: 'experience' | 'education'; value: Timeline; on: boolean }
  | { id: string; kind: 'skill'; value: { name: string }; on: boolean }
  | { id: string; kind: 'project'; value: Project; on: boolean };

type State =
  | { step: 'idle' } | { step: 'reading' } | { step: 'applying' }
  | { step: 'review'; items: Item[] }
  | { step: 'done'; text: string };

const fieldNames: Record<FieldKey, string> = {
  name: 'Name', title: 'Title', about: 'Bio', email: 'Email', github: 'GitHub', linkedin: 'LinkedIn',
};

function itemsFrom(found: Found, plan: Plan): Item[] {
  return [
    ...plan.fill.filter((key): key is FieldKey => key in fieldNames)
      .map(key => ({ id: 'f-' + key, kind: 'field' as const, key, value: found[key], on: true })),
    ...plan.add.experience.map((value, i) => ({ id: 'x-' + i, kind: 'experience' as const, value, on: true })),
    ...plan.add.education.map((value, i) => ({ id: 'e-' + i, kind: 'education' as const, value, on: true })),
    ...plan.add.skills.map((value, i) => ({ id: 's-' + i, kind: 'skill' as const, value, on: true })),
    ...plan.add.projects.map((value, i) => ({ id: 'p-' + i, kind: 'project' as const, value, on: true })),
  ];
}

// Only the ticked items, in the shape /resume/apply expects.
function selection(items: Item[]): Found {
  const found: Found = { name: '', title: '', about: '', email: '', github: '', linkedin: '',
    experience: [], education: [], skills: [], projects: [] };
  for (const item of items) {
    if (!item.on) continue;
    if (item.kind === 'field') found[item.key] = item.value;
    else if (item.kind === 'skill') found.skills.push(item.value);
    else if (item.kind === 'project') found.projects.push(item.value);
    else found[item.kind].push(item.value);
  }
  return found;
}

function monthLabel(value: string | null) {
  return value ? new Date(value + '-01T00:00:00Z')
    .toLocaleDateString('en', { month: 'short', year: 'numeric', timeZone: 'UTC' }) : '';
}

function Editor({ item, change }: { item: Item; change: (value: Item['value']) => void }) {
  if (item.kind === 'field') {
    return item.key === 'about'
      ? <textarea className="lf-textarea" rows={3} maxLength={500} value={item.value} aria-label="Bio"
          onChange={event => change(event.target.value)} />
      : <input className="lf-input" value={item.value} aria-label={fieldNames[item.key]}
          onChange={event => change(event.target.value)} />;
  }
  if (item.kind === 'project') {
    const v = item.value;
    return <div className="lf-resume-edit">
      <input className="lf-input" value={v.name} maxLength={120} aria-label="Project name"
        onChange={event => change({ ...v, name: event.target.value })} />
      <textarea className="lf-textarea" rows={2} maxLength={2000} value={v.description} aria-label="Project description"
        onChange={event => change({ ...v, description: event.target.value })} />
      <input className="lf-input" value={v.repositoryUrl} placeholder="https://github.com/…" aria-label="GitHub repository"
        onChange={event => change({ ...v, repositoryUrl: event.target.value })} />
    </div>;
  }
  if (item.kind === 'experience' || item.kind === 'education') {
    const v = item.value;
    const work = item.kind === 'experience';
    return <div className="lf-resume-edit">
      <input className="lf-input" value={v.name} maxLength={120} aria-label={work ? 'Role' : 'Degree or field'}
        onChange={event => change({ ...v, name: event.target.value })} />
      <input className="lf-input" value={v.organization} maxLength={120} aria-label={work ? 'Organization' : 'School'}
        onChange={event => change({ ...v, organization: event.target.value })} />
      <div className="lf-resume-months">
        <label>From<input className="lf-input" type="month" value={v.start ?? ''}
          onChange={event => change({ ...v, start: event.target.value || null })} /></label>
        <label>To (empty if ongoing)<input className="lf-input" type="month" value={v.end ?? ''}
          onChange={event => change({ ...v, end: event.target.value || null })} /></label>
      </div>
      <textarea className="lf-textarea" rows={2} maxLength={1000} value={v.description} aria-label="Description"
        onChange={event => change({ ...v, description: event.target.value })} />
    </div>;
  }
  return null;
}

function Row({ item, toggle, change }: { item: Item; toggle: () => void; change: (value: Item['value']) => void }) {
  const [editing, setEditing] = useState(false);
  let title = '';
  let detail = '';
  if (item.kind === 'field') { title = fieldNames[item.key]; detail = item.value; }
  else if (item.kind === 'skill') { detail = item.value.name; }
  else if (item.kind === 'project') { title = item.value.name; detail = item.value.description; }
  else {
    title = item.value.name;
    const dates = item.value.start ? `${monthLabel(item.value.start)} – ${item.value.end ? monthLabel(item.value.end) : 'now'}` : '';
    detail = [item.value.organization, dates].filter(Boolean).join(' · ');
  }
  return <li className="lf-resume-item" data-off={!item.on}>
    <label className="lf-resume-check">
      <input type="checkbox" checked={item.on} onChange={toggle} />
      <span>{title && <strong>{title}</strong>}<span className="lf-resume-detail">{detail}</span></span>
    </label>
    {item.kind !== 'skill' && <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" aria-expanded={editing}
      disabled={!item.on} onClick={() => setEditing(value => !value)}>{editing ? 'Done' : 'Edit'}</button>}
    {editing && item.on && <div className="lf-resume-editor"><Editor item={item} change={change} /></div>}
  </li>;
}

const groups: [string, Item['kind']][] = [
  ['Profile and links', 'field'], ['Experience', 'experience'], ['Education', 'education'],
  ['Skills', 'skill'], ['Projects', 'project'],
];

export function ResumeImport({ accessToken, onImported }: { accessToken?: string; onImported: () => void }) {
  const [state, setState] = useState<State>({ step: 'idle' });
  const [error, setError] = useState('');
  const auth = { Authorization: `Bearer ${accessToken}` };

  async function read(file: File) {
    setError('');
    if (file.type !== 'application/pdf') { setError('Choose a PDF file.'); return; }
    if (file.size > 4_500_000) { setError('Use a PDF under 4.5 MB.'); return; }
    setState({ step: 'reading' });
    try {
      const response = await fetch('/api/portfolio/resume/read', {
        method: 'POST', headers: { ...auth, 'Content-Type': 'application/pdf' }, body: file,
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) { setError(body?.error?.message || 'Couldn’t read that resume. Try again.'); setState({ step: 'idle' }); return; }
      setState({ step: 'review', items: itemsFrom(body.found, body.plan) });
    } catch {
      setError('Couldn’t reach the server. Try again.');
      setState({ step: 'idle' });
    }
  }

  async function apply(items: Item[]) {
    const chosen = items.filter(item => item.on).length;
    setState({ step: 'applying' });
    try {
      const response = await fetch('/api/portfolio/resume/apply', {
        method: 'POST', headers: { ...auth, 'Content-Type': 'application/json' }, body: JSON.stringify(selection(items)),
      });
      if (!response.ok) throw new Error();
      const result: { filled: string[]; added: Record<string, number> } = await response.json();
      const done = result.filled.length + Object.values(result.added).reduce((sum, count) => sum + count, 0);
      onImported();
      setState({ step: 'done', text: done < chosen
        ? `Imported ${done} of ${chosen} items. ${chosen - done} didn’t pass the editor’s checks (for example an end month before the start, or an invalid email) and were skipped.`
        : `Imported ${done} ${done === 1 ? 'item' : 'items'}. Everything you had already written was kept.` });
    } catch {
      setError('Couldn’t import. Nothing was changed. Try again.');
      setState({ step: 'idle' });
    }
  }

  function update(id: string, patch: Partial<Item>) {
    setState(current => current.step === 'review'
      ? { ...current, items: current.items.map(item => item.id === id ? { ...item, ...patch } as Item : item) }
      : current);
  }

  const busy = state.step === 'reading' || state.step === 'applying';
  return <section className="lf-resume-import" aria-label="Import from resume">
    <div className="lf-resume-import-head">
      <Icon name="upload" size={16} />
      <div>
        <strong>Have a resume?</strong>
        <p className="lf-hint">Import it to fill your portfolio. You choose what to add, and nothing you wrote is replaced.</p>
      </div>
      <label className="lf-btn lf-btn--secondary lf-btn--sm lf-file" aria-disabled={busy}>
        {state.step === 'reading' ? 'Reading…' : 'Import from resume'}
        <input id={resumeInputId} type="file" accept="application/pdf" disabled={busy}
          onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void read(file); }} />
      </label>
    </div>
    {state.step === 'reading' && <p className="lf-hint" role="status">Reading your resume. This takes a few seconds…</p>}
    {state.step === 'review' && (state.items.length === 0
      ? <div className="lf-resume-review" role="status">
          <p>Your portfolio already has everything this resume contains. Nothing to add.</p>
          <div className="lf-resume-actions">
            <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" onClick={() => setState({ step: 'idle' })}>Close</button>
          </div>
        </div>
      : <div className="lf-resume-review">
          <p className="lf-hint">Untick anything you don’t want, or edit it first. Fields you already filled aren’t listed.</p>
          {groups.map(([label, kind]) => {
            const items = state.items.filter(item => item.kind === kind);
            if (!items.length) return null;
            return <fieldset key={label} className="lf-resume-group">
              <legend>{label}</legend>
              <ul>{items.map(item => <Row key={item.id} item={item}
                toggle={() => update(item.id, { on: !item.on })}
                change={value => update(item.id, { value } as Partial<Item>)} />)}</ul>
            </fieldset>;
          })}
          <div className="lf-resume-actions">
            <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" onClick={() => setState({ step: 'idle' })}>Cancel</button>
            {(() => {
              const chosen = state.items.filter(item => item.on).length;
              return <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" disabled={!chosen}
                onClick={() => void apply(state.items)}>Import {chosen} {chosen === 1 ? 'item' : 'items'}</button>;
            })()}
          </div>
        </div>)}
    {state.step === 'applying' && <p className="lf-hint" role="status">Importing…</p>}
    {state.step === 'done' && <p className="lf-hint" role="status">{state.text}</p>}
    {error && <p className="lf-error" role="alert"><Icon name="alert" />{error}</p>}
  </section>;
}
