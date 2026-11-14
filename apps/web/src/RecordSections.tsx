import React, { useEffect, useState } from 'react';

export const recordLabels = { Education: 'education', Experience: 'experience', Skills: 'skills' } as const;
export type RecordSection = typeof recordLabels[keyof typeof recordLabels];
type Entry = { name: string; organization?: string; start?: string | null; end?: string | null; description?: string };
type Records = Record<RecordSection, Entry[]>;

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

export function RecordEditor({ section, saved, save }: {
  section: RecordSection; saved: Entry[]; save: (section: RecordSection, entries: Entry[]) => Promise<void>;
}) {
  const [entries, setEntries] = useState(() => saved.map((entry, id) => ({ id, entry })));
  const [nextId, setNextId] = useState(saved.length);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const timeline = section !== 'skills';
  const invalidDate = (entry: Entry) => Boolean(entry.end && (!entry.start || entry.end < entry.start));

  function move(index: number, offset: number) {
    const reordered = [...entries];
    [reordered[index], reordered[index + offset]] = [reordered[index + offset], reordered[index]];
    setEntries(reordered);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (saving || entries.some(({ entry }) => invalidDate(entry))) return;
    setSaving(true);
    setMessage('');
    try {
      await save(section, entries.map(({ entry }) => entry));
      setMessage('Entries saved to your draft.');
    } catch {
      setMessage('Could not save your entries. Your edits are still here. Try again.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="record-form" onSubmit={submit} onChange={() => setMessage('')}>
      <fieldset disabled={saving} className="record-controls">
        {entries.length === 0 && <p>No entries yet.</p>}
        {entries.map(({ id, entry }, index) => {
          function change(key: keyof Entry, value: string) {
            setEntries(entries.map(item => item.id === id ? { id, entry: { ...item.entry, [key]: value } } : item));
          }
          return (
            <fieldset className="record-entry" key={id}>
              <legend>Entry {index + 1}</legend>
              <label>{section === 'education' ? 'Degree or program' : section === 'experience' ? 'Job title' : 'Skill'}
                <input required maxLength={120} value={entry.name} onChange={event => change('name', event.target.value)} />
              </label>
              {timeline && <>
                <label>{section === 'education' ? 'School' : 'Organization'}
                  <input required maxLength={120} value={entry.organization ?? ''} onChange={event => change('organization', event.target.value)} />
                </label>
                <label>Start month<input type="month" min="1000-01" max="9999-12" value={entry.start ?? ''} onChange={event => change('start', event.target.value)} /></label>
                <label>End month<input type="month" min="1000-01" max="9999-12" value={entry.end ?? ''} aria-invalid={invalidDate(entry)} onChange={event => change('end', event.target.value)} /></label>
                {invalidDate(entry) && <p className="field-error" role="alert">Choose a start month on or before the end month.</p>}
                <label>Description<textarea maxLength={1000} value={entry.description ?? ''} onChange={event => change('description', event.target.value)} /></label>
              </>}
              <div className="record-actions">
                <button type="button" disabled={index === 0} onClick={() => { setMessage(''); move(index, -1); }}>Move up</button>
                <button type="button" disabled={index === entries.length - 1} onClick={() => { setMessage(''); move(index, 1); }}>Move down</button>
                <button type="button" onClick={() => { setMessage(''); setEntries(entries.filter(item => item.id !== id)); }}>Remove</button>
              </div>
            </fieldset>
          );
        })}
        <div className="record-actions">
          <button type="button" className="button button-outline" disabled={entries.length >= 50} onClick={() => {
            setMessage('');
            setEntries([...entries, { id: nextId, entry: { name: '' } }]);
            setNextId(nextId + 1);
          }}>Add entry</button>
          <button className="button button-primary" disabled={entries.some(({ entry }) => invalidDate(entry))}>
            {saving ? 'Saving…' : 'Save section'}
          </button>
        </div>
      </fieldset>
      {message && <p role="status">{message}</p>}
    </form>
  );
}

export function RecordPreview({ records }: { records?: Records }) {
  if (!records) return null;
  return Object.entries(recordLabels).map(([label, section]) => records[section].length > 0 && (
    <section className="record-preview" key={section}>
      <h4>{label}</h4>
      <ul>{records[section].map((entry, index) => (
        <li key={index}>
          <strong>{entry.name}</strong>
          {entry.organization && <span> · {entry.organization}</span>}
          {entry.start && <p>{entry.start}{entry.end ? ` to ${entry.end}` : ''}</p>}
          {entry.description && <p>{entry.description}</p>}
        </li>
      ))}</ul>
    </section>
  ));
}
