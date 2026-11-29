// Lumi: a small writing helper that sits beside the focused field. A lime ✦ at the
// field's right edge opens a popover with field-specific actions (write from README,
// polish, shorter, more professional, 3 headlines). Nothing changes until Insert.
import React, { useEffect, useId, useRef, useState } from 'react';

const path = '/api/portfolio/lumi/suggest';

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

export function LumiGreeting({ accessToken }: { accessToken?: string }) {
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
    // Focus the first empty, Lumi-enabled field.
    requestAnimationFrame(() => {
      const empty = Array.from(document.querySelectorAll<HTMLTextAreaElement | HTMLInputElement>('[data-lumi-field]'))
        .find(element => !(element.value ?? '').trim());
      empty?.focus();
    });
  }

  return <dialog ref={dialog} className="lumi-greeting" aria-label="Meet Lumi">
    {show && <div>
      <div className="lumi-greeting-avatar" aria-hidden="true">✦</div>
      <h2>Hi, I'm Lumi.</h2>
      <p>I help you write your portfolio. Click into any field and I'll offer suggestions — write a description from your project's README, polish your bio, propose headlines. You decide what stays.</p>
      <footer>
        <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={dismiss}>Later</button>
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
      <span aria-hidden="true">✦</span>
    </button>
    {open && <div id={id} className="lumi-popover" role="dialog" aria-label="Lumi suggestions">
      <header><span aria-hidden="true">✦</span><strong>Lumi</strong></header>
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
