import React, { useEffect, useId, useRef, useState } from 'react';
import { useDraftAutosave } from './useDraftAutosave';
import { LumiHelper, type LumiField } from './Lumi';
import { Icon } from './ui/Icon';
import { SyncStatus } from './ui/SyncStatus';

export const recordLabels = { Education: 'education', Experience: 'experience', Skills: 'skills' } as const;
export type RecordSection = typeof recordLabels[keyof typeof recordLabels];
export type Entry = { name: string; organization?: string; start?: string | null; end?: string | null; description?: string };
export type Records = Record<RecordSection, Entry[]>;

export function useRecords(accessToken?: string) {
  const [records, setRecords] = useState<Records>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!accessToken) return;
    const controller = new AbortController();
    fetch('/api/portfolio/records', {
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: 'no-store',
      signal: controller.signal,
    }).then(async response => {
      if (!response.ok) throw new Error();
      setRecords(await response.json());
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not load your saved entries.');
    });
    return () => controller.abort();
  }, [accessToken, attempt]);

  async function save(section: RecordSection, entries: Entry[]) {
    const response = await fetch('/api/portfolio/records', {
      method: 'PATCH',
      headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        section,
        entries: entries.map(entry => section === 'skills' ? entry :
          { ...entry, start: entry.start || null, end: entry.end || null }),
      }),
    });
    if (!response.ok) throw new Error();
    const saved: Records = await response.json();
    setRecords(previous => previous && ({ ...previous, [section]: saved[section] }));
  }

  return { records, error, save, retry: () => { setError(''); setAttempt(value => value + 1); } };
}

const nameLabels = { education: 'Degree or program', experience: 'Job title', skills: 'Skill' } as const;

function monthLabel(value?: string | null) {
  const [year, month] = (value ?? '').split('-').map(Number);
  if (!year || !month) return value ?? '';
  return new Date(Date.UTC(year, month - 1)).toLocaleDateString('en', { month: 'short', year: 'numeric', timeZone: 'UTC' });
}

export function RecordEditor({ section, saved, save, onPreview, accessToken }: {
  onPreview: (section: RecordSection, entries: Entry[]) => void;
  section: RecordSection; saved: Entry[]; save: (section: RecordSection, entries: Entry[]) => Promise<void>;
  accessToken?: string;
}) {
  const [entries, setRows] = useState(() => saved.map((entry, id) => ({ id, entry })));
  const [nextId, setNextId] = useState(saved.length);
  const [pending, setPending] = useState<Entry[]>();
  const [focusId, setFocusId] = useState<number>();
  const [skill, setSkill] = useState('');
  const list = useRef<HTMLOListElement & HTMLUListElement>(null);
  const uid = useId();
  const timeline = section !== 'skills';
  const invalidDate = (entry: Entry) => Boolean(entry.end && (!entry.start || entry.end < entry.start));
  const incomplete = entries.some(({ entry }) => !entry.name.trim() ||
    (timeline && (!entry.organization?.trim() || invalidDate(entry))));

  const autosave = useDraftAutosave(pending, entries => save(section, entries));

  useEffect(() => {
    if (focusId === undefined) return;
    list.current?.querySelector<HTMLInputElement>(`[data-entry="${focusId}"] input`)?.focus();
    setFocusId(undefined);
  }, [focusId]);

  function setEntries(rows: typeof entries) {
    setRows(rows);
    const values = rows.map(({ entry }) => entry);
    const valid = values.every(entry => entry.name.trim() && (!timeline ||
      (entry.organization?.trim() && !invalidDate(entry))));
    setPending(valid ? values : undefined);
    onPreview(section, valid ? values : values.map(entry =>
      invalidDate(entry) ? { ...entry, end: null } : entry
    ));
  }

  function move(index: number, offset: number) {
    const reordered = [...entries];
    [reordered[index], reordered[index + offset]] = [reordered[index + offset], reordered[index]];
    setEntries(reordered);
  }

  function add(entry: Entry) {
    setEntries([...entries, { id: nextId, entry }]);
    setNextId(nextId + 1);
    return nextId;
  }

  function addSkill() {
    if (!skill.trim() || entries.length >= 50) return;
    add({ name: skill.trim() });
    setSkill('');
  }

  const status = autosave.status === 'saving' ? 'saving'
    : autosave.status === 'saved' && pending ? 'saved'
      : autosave.status === 'error' && pending ? 'error' : 'idle';
  const noun = section === 'education' ? 'education' : 'experience';
  const addEntry = <button type="button" className="lf-btn lf-btn--secondary" disabled={entries.length >= 50}
    onClick={() => setFocusId(add({ name: '' }))}><Icon name="plus" size={14} />Add {noun}</button>;

  return (
    <form className="lf-records" data-section={section} onSubmit={event => event.preventDefault()}>
      {timeline ? (entries.length === 0 ? (
        <div className="lf-empty">
          <Icon name={section === 'education' ? 'education' : 'experience'} size={22} />
          <p className="lf-empty-title">No entries yet.</p>
          <p>{section === 'education'
            ? 'Add degrees, bootcamps, or courses that support the work you show.'
            : 'Add roles, internships, or freelance work. Each entry becomes part of your timeline.'}</p>
          {addEntry}
        </div>
      ) : <>
        <ol className="lf-timeline" ref={list}>
          {entries.map(({ id, entry }, index) => {
            function change(key: keyof Entry, value: string) {
              setEntries(entries.map(item => item.id === id ? { id, entry: { ...item.entry, [key]: value } } : item));
            }
            const start = monthLabel(entry.start);
            const range = start ? `${start} to ${entry.end ? monthLabel(entry.end) : 'present'}` : '';
            const field = `${uid}-${id}`;
            return (
              <li key={id} data-entry={id} className="lf-timeline-item">
                <fieldset className="lf-record">
                  <legend className="lf-visually-hidden">Entry {index + 1}</legend>
                  <div className="lf-record-head">
                    <div className="lf-record-summary" aria-hidden="true">
                      <strong>{entry.name.trim() || (section === 'education' ? 'New education entry' : 'New role')}</strong>
                      {(entry.organization?.trim() || range) && <span>
                        {entry.organization?.trim()}{entry.organization?.trim() && range ? ', ' : ''}{range}
                      </span>}
                    </div>
                    <div className="lf-record-tools">
                      <button type="button" className="lf-icon-btn" aria-label="Move up" title="Move up" disabled={index === 0}
                        onClick={() => { move(index, -1); }}><Icon name="up" /></button>
                      <button type="button" className="lf-icon-btn" aria-label="Move down" title="Move down"
                        disabled={index === entries.length - 1} onClick={() => { move(index, 1); }}><Icon name="down" /></button>
                      <button type="button" className="lf-icon-btn" data-tone="danger" aria-label="Remove" title="Remove"
                        onClick={() => { setEntries(entries.filter(item => item.id !== id)); }}><Icon name="trash" /></button>
                    </div>
                  </div>
                  <div className="lf-record-grid">
                    <label className="lf-field lf-span-2"><span className="lf-label">{nameLabels[section]}</span>
                      <input className="lf-input" required maxLength={120} autoComplete="off" value={entry.name} onChange={event => change('name', event.target.value)} />
                    </label>
                    <label className="lf-field lf-span-2"><span className="lf-label">{section === 'education' ? 'School' : 'Organization'}</span>
                      <input className="lf-input" required maxLength={120} autoComplete="off" value={entry.organization ?? ''} onChange={event => change('organization', event.target.value)} />
                    </label>
                    <label className="lf-field"><span className="lf-label">Start month</span>
                      <input className="lf-input" type="month" min="1000-01" max="9999-12" value={entry.start ?? ''} onChange={event => change('start', event.target.value)} />
                    </label>
                    <label className="lf-field"><span className="lf-label">End month</span>
                      <input className="lf-input" type="month" min="1000-01" max="9999-12" value={entry.end ?? ''} aria-invalid={invalidDate(entry)}
                        aria-describedby={`${field}-end`} onChange={event => change('end', event.target.value)} />
                    </label>
                    {invalidDate(entry)
                      ? <p className="lf-error lf-span-2" role="alert"><Icon name="alert" />Choose a start month on or before the end month.</p>
                      : <p id={`${field}-end`} className="lf-hint lf-span-2">Leave the end month empty if this is ongoing.</p>}
                    <label className="lf-field lf-span-2"><span className="lf-label">Description</span>
                      {(() => {
                        const lumiField: LumiField | null = section === 'experience' ? 'experience_description'
                          : section === 'education' ? 'education_description' : null;
                        const control = <textarea className="lf-textarea" rows={3} maxLength={1000} value={entry.description ?? ''} onChange={event => change('description', event.target.value)} />;
                        if (!lumiField || !accessToken) return control;
                        return <LumiHelper field={lumiField} value={entry.description ?? ''} accessToken={accessToken}
                          onInsert={text => change('description', text)}>{control}</LumiHelper>;
                      })()}
                    </label>
                  </div>
                </fieldset>
              </li>
            );
          })}
        </ol>
        <div className="lf-row-actions">{addEntry}</div>
      </>) : <>
        {entries.length === 0
          ? <p className="lf-hint">No entries yet.</p>
          : <ul className="lf-skill-list" ref={list}>
            {entries.map(({ id, entry }, index) => (
              <li key={id} data-entry={id} className="lf-skill">
                <fieldset>
                  <legend className="lf-visually-hidden">Entry {index + 1}</legend>
                  <label className="lf-visually-hidden" htmlFor={`${uid}-${id}`}>Skill</label>
                  <input id={`${uid}-${id}`} className="lf-skill-input" required maxLength={120} autoComplete="off" value={entry.name}
                    size={Math.max(3, entry.name.length)}
                    onChange={event => setEntries(entries.map(item => item.id === id ? { id, entry: { ...item.entry, name: event.target.value } } : item))} />
                  <span className="lf-skill-tools">
                    <button type="button" className="lf-icon-btn" aria-label={`Move ${entry.name || 'skill'} earlier`}
                      title="Move earlier" disabled={index === 0} onClick={() => { move(index, -1); }}><Icon name="left" size={14} /></button>
                    <button type="button" className="lf-icon-btn" aria-label={`Move ${entry.name || 'skill'} later`}
                      title="Move later" disabled={index === entries.length - 1} onClick={() => { move(index, 1); }}><Icon name="right" size={14} /></button>
                    <button type="button" className="lf-icon-btn" data-tone="danger" aria-label={`Remove ${entry.name || 'skill'}`}
                      title="Remove" onClick={() => { setEntries(entries.filter(item => item.id !== id)); }}><Icon name="close" size={14} /></button>
                  </span>
                </fieldset>
              </li>
            ))}
          </ul>}
        <div className="lf-composer">
          <label className="lf-label" htmlFor={`${uid}-new`}>Add a skill</label>
          <div className="lf-composer-row">
            <input id={`${uid}-new`} className="lf-input" maxLength={120} placeholder="e.g. TypeScript…" autoComplete="off"
              aria-describedby={`${uid}-new-hint`} value={skill} disabled={entries.length >= 50}
              onChange={event => setSkill(event.target.value)}
              onKeyDown={event => {
                if (event.key !== 'Enter') return;
                event.preventDefault();
                addSkill();
              }} />
            <button type="button" className="lf-btn lf-btn--secondary" disabled={!skill.trim() || entries.length >= 50}
              onClick={addSkill}><Icon name="plus" size={14} />Add skill</button>
          </div>
          <p id={`${uid}-new-hint`} className="lf-hint">Press Enter to add. Use the arrows on a skill to reorder it.</p>
        </div>
      </>}
      {incomplete && <p className="lf-callout"><Icon name="edit" />
        {timeline ? 'Complete the required fields to save this section.' : 'Fill in or remove empty skills to save this section.'}
      </p>}
      <SyncStatus state={status} saving="Saving section…" saved="Section saved."
        error="Could not save this section. Your edits are still here."
        retryLabel="Retry section save" onRetry={autosave.retry} />
    </form>
  );
}
