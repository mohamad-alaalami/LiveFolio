// Lumi: a small writing helper that sits beside the focused field. Lumi's face at the
// field's right edge opens a popover with field-specific actions (write from README,
// polish, shorter, more professional, 3 headlines). Nothing changes until Insert.
import React, { useEffect, useId, useRef, useState } from 'react';

const path = '/api/portfolio/lumi/suggest';

// Lumi's face: LiveFolio's lime "live" dot with eyes and a smile (the agreed design).
export function LumiAvatar({ size = 24 }: { size?: number }) {
  return <svg className="lumi-avatar" width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" focusable="false">
    <circle cx="20" cy="20" r="17" fill="#d8f35d" stroke="#251534" strokeWidth="2" />
    <g className="lumi-eyes">
      <ellipse cx="15" cy="18" rx="2.1" ry="2.7" fill="#251534" />
      <ellipse cx="25" cy="18" rx="2.1" ry="2.7" fill="#251534" />
    </g>
    <path d="M15.5 24.5q4.5 3.4 9 0" fill="none" stroke="#251534" strokeWidth="2.2" strokeLinecap="round" />
  </svg>;
}

export type LumiField =
  | 'about' | 'project_description' | 'experience_description' | 'education_description' | 'title';

export type LumiAction =
  | 'polish' | 'shorter' | 'professional' | 'bio_from_notes' | 'write_from_readme' | 'headlines';

type Context = {
  projectId?: string;         // for write_from_readme
  hasRepository?: boolean;    // for write_from_readme
  hasNotes?: boolean;         // for bio_from_notes availability
};

const ACTION_LABELS: Record<LumiAction, string> = {
  polish: 'Polish',
  shorter: 'Shorter',
  professional: 'More professional',
  bio_from_notes: 'Turn notes into a bio',
  write_from_readme: 'Write from README',
  headlines: 'Suggest 3 headlines',
};

const FIELD_ACTIONS: Record<LumiField, LumiAction[]> = {
  about: ['polish', 'shorter', 'professional', 'bio_from_notes'],
  project_description: ['write_from_readme', 'polish', 'shorter', 'professional'],
  experience_description: ['polish', 'shorter', 'professional'],
  education_description: ['polish', 'shorter', 'professional'],
  title: ['headlines'],
};

// Shared across the editor: remember if Lumi has introduced itself to this browser.
const GREETING_KEY = 'lumi_greeting_v1';
function greetedBefore(): boolean {
  try { return localStorage.getItem(GREETING_KEY) === 'done'; } catch { return false; }
}
function markGreeted() {
  try { localStorage.setItem(GREETING_KEY, 'done'); } catch {}
}

export function LumiGreeting({ accessToken, onShowMe, onImport }: { accessToken?: string; onShowMe?: () => void; onImport?: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [show, setShow] = useState(false);

  useEffect(() => {
    if (!accessToken || greetedBefore()) return;
    // Wait a beat so the editor isn't ambushed before it paints.
    const timer = setTimeout(() => { setShow(true); dialog.current?.showModal(); }, 500);
    return () => clearTimeout(timer);
  }, [accessToken]);

  function dismiss() {
    markGreeted();
    setShow(false);
    dialog.current?.close();
  }

  function showMe() {
    markGreeted();
    setShow(false);
    dialog.current?.close();
    // Go to About, put the cursor in the bio and open Lumi's card there, so the first
    // visit shows what Lumi offers (the editor opens on Template, which has no Lumi fields).
    onShowMe?.();
    let tries = 0;
    (function openOnBio() {
      const bio = document.querySelector<HTMLTextAreaElement>('[data-lumi-field="about"]');
      if (!bio) { if (++tries < 30) requestAnimationFrame(openOnBio); return; }
      bio.focus();
      bio.closest('.lumi-wrap')?.querySelector<HTMLButtonElement>('.lumi-trigger[aria-expanded="false"]')?.click();
    })();
  }

  // Opens the Profile section and its resume file picker (still inside the click, so the
  // browser allows the picker to open).
  function importResume() {
    markGreeted();
    setShow(false);
    dialog.current?.close();
    onImport?.();
    let tries = 0;
    (function openPicker() {
      const input = document.getElementById('resume-import-input') as HTMLInputElement | null;
      if (!input) { if (++tries < 30) requestAnimationFrame(openPicker); return; }
      input.click();
    })();
  }

  return <dialog ref={dialog} className="lumi-greeting" aria-label="Meet Lumi">
    {show && <div>
      <div className="lumi-greeting-avatar"><LumiAvatar size={64} /></div>
      <h2>Hi, I'm Lumi.</h2>
      <p>I help you write your portfolio. Click into any field and I'll offer suggestions. I can write a description from your project's README, polish your bio, or propose headlines. You decide what stays.</p>
      <footer>
        <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={dismiss}>Later</button>
        {onImport && <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={importResume}>Import my resume</button>}
        <button type="button" className="lf-btn lf-btn--primary lf-btn--sm" onClick={showMe}>Show me</button>
      </footer>
    </div>}
  </dialog>;
}

// Wrap any single input/textarea. The icon is absolutely placed over the field's top-right
// corner. Visible when the field is focused or hovered, and when Lumi has a suggestion.
export function LumiHelper({ field, value, onInsert, context, accessToken, children }: {
  field: LumiField;
  value: string;
  onInsert: (text: string) => void;
  context?: Context;
  accessToken?: string;
  children: React.ReactElement;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [suggestion, setSuggestion] = useState('');
  const [options, setOptions] = useState<string[]>([]);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const id = useId();

  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    function onDown(event: PointerEvent) {
      if (!wrapperRef.current?.contains(event.target as Node)) setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') { setOpen(false); triggerRef.current?.focus(); }
    }
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onDown); document.removeEventListener('keydown', onKey); };
  }, [open]);

  async function ask(action: LumiAction) {
    if (!accessToken) return;
    setBusy(true); setError(''); setSuggestion(''); setOptions([]);
    try {
      const response = await fetch(path, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, field, current_text: value, project_id: context?.projectId }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(body?.error?.message || 'Lumi had trouble with that. Try again.');
        return;
      }
      if (body?.options?.length) { setOptions(body.options); setSuggestion(body.options[0] ?? ''); }
      else setSuggestion(body?.text ?? '');
    } catch {
      setError('Couldn’t reach Lumi. Try again.');
    } finally { setBusy(false); }
  }

  const actions = FIELD_ACTIONS[field];
  const needsText = (action: LumiAction) => ['polish', 'shorter', 'professional', 'bio_from_notes'].includes(action);
  const isEnabled = (action: LumiAction) => {
    if (action === 'write_from_readme') return context?.hasRepository ?? false;
    if (needsText(action)) return value.trim().length > 0;
    return true;
  };

  return <div className="lumi-wrap" ref={wrapperRef}>
    {React.cloneElement(children, { 'data-lumi-field': field, 'aria-describedby': open ? id : undefined })}
    <button ref={triggerRef} type="button" className="lumi-trigger" aria-expanded={open} aria-haspopup="dialog"
      aria-label={open ? 'Close Lumi' : 'Ask Lumi for help with this field'}
      onClick={() => { setOpen(value => !value); setError(''); setSuggestion(''); setOptions([]); }}>
      <LumiAvatar size={24} />
    </button>
    {open && <div id={id} className="lumi-popover" role="dialog" aria-label="Lumi suggestions">
      <header><LumiAvatar size={20} /><strong>Lumi</strong></header>
      <div className="lumi-actions">{actions.map(action => {
        const enabled = isEnabled(action);
        const hint = !enabled
          ? action === 'write_from_readme' ? 'Add a GitHub repository first.' : 'Write something first and I’ll help.'
          : undefined;
        return <button key={action} type="button" className="lf-btn lf-btn--secondary lf-btn--sm"
          disabled={!enabled || busy} onClick={() => void ask(action)} title={hint}>{ACTION_LABELS[action]}</button>;
      })}</div>
      {busy && <p className="lumi-status" role="status">Thinking…</p>}
      {error && <p className="lumi-error" role="alert">{error}</p>}
      {options.length > 1 && <div className="lumi-options" role="radiogroup" aria-label="Choose a headline">
        {options.map(option => <label key={option} className={option === suggestion ? 'lumi-option lumi-option--on' : 'lumi-option'}>
          <input type="radio" name={id + '-opt'} checked={option === suggestion} onChange={() => setSuggestion(option)} />
          <span>{option}</span>
        </label>)}
      </div>}
      {suggestion && options.length <= 1 && <textarea className="lf-textarea lumi-draft" value={suggestion} rows={4}
        onChange={event => setSuggestion(event.target.value)} aria-label="Suggested text" />}
      {suggestion && <footer>
        <button type="button" className="lf-btn lf-btn--ghost lf-btn--sm" onClick={() => setSuggestion('')}>Discard</button>
        <button type="button" className="lf-btn lf-btn--primary lf-btn--sm"
          onClick={() => { onInsert(suggestion); setOpen(false); }}>Insert</button>
      </footer>}
    </div>}
  </div>;
}
