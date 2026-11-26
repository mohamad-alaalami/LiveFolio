import React from 'react';
import { ImageUpload, type useImageAsset } from '../ImageAsset';
import { fieldError, personalFields } from '../personalFields.js';
import type { usePersonalDraft } from '../usePersonalDraft';
import type { useDraftAutosave } from '../useDraftAutosave';
import { Icon, type IconName } from '../ui/Icon';
import { SyncStatus } from '../ui/SyncStatus';

type Field = { key: string; label: string; limit: number; multiline?: boolean; type?: string };

const autoComplete: Record<string, string> = {
  name: 'name', title: 'organization-title', about: 'off', email: 'email', website: 'url', github: 'url', linkedin: 'url',
};
const linkIcons: Record<string, IconName> = { email: 'mail', website: 'globe', github: 'github', linkedin: 'linkedin' };
const placeholders: Record<string, string> = {
  name: 'Your name…',
  title: 'What you do, in a few words…',
  about: 'What do you build, who do you build it for, and what are you exploring right now…',
  email: 'name@example.com',
  website: 'https://your-site.com',
  github: 'https://github.com/username',
  linkedin: 'https://linkedin.com/in/username',
};

export function PersonalSection({ section, personal, autosave, portrait }: {
  section: 'Profile' | 'About' | 'Links';
  personal: ReturnType<typeof usePersonalDraft>;
  autosave: ReturnType<typeof useDraftAutosave>;
  portrait: ReturnType<typeof useImageAsset>;
}) {
  const fields: Field[] = personalFields[section];

  return (
    <div className="lf-personal" data-section={section.toLowerCase()}>
      {section === 'Links' && <p className="lf-hint">Every link is optional. Add only the places you want visitors to open.</p>}
      {section === 'Profile' && <div className="lf-personal-portrait">
        <ImageUpload label="Upload portrait" asset={portrait} shape="circle" />
      </div>}
      {fields.map(field => {
        const id = `builder-${field.key}`;
        const value = personal.fields[field.key] ?? '';
        const error = fieldError(field, value);
        const counted = field.key === 'name' || field.key === 'title' || field.key === 'about';
        const describedBy = [error && `${id}-error`, field.key === 'about' && `${id}-prompts`,
          field.key === 'website' && `${id}-hint`].filter(Boolean).join(' ');
        const props = {
          id, value, disabled: personal.status !== 'ready', 'aria-invalid': Boolean(error),
          'aria-describedby': describedBy || undefined,
          placeholder: placeholders[field.key],
          name: field.key,
          autoComplete: autoComplete[field.key],
          spellCheck: field.type === 'email' || field.type === 'url' ? false : undefined,
          onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
            const next = event.target.value;
            personal.edit(field.key, next, !fieldError(field, next));
          },
        };
        const icon = linkIcons[field.key];
        return (
          <div key={field.key} className="lf-field" data-field={field.key}>
            <div className="lf-label-row">
              <label className="lf-label" htmlFor={id}>{field.label}</label>
              {counted && <span className="lf-counter" data-near={value.length > field.limit * .9} aria-hidden="true">
                {value.length}/{field.limit}
              </span>}
            </div>
            {field.multiline
              ? <textarea {...props} className="lf-textarea" rows={8} />
              : icon
                ? <span className="lf-affix"><Icon name={icon} /><input {...props} className="lf-input" type={field.type ?? 'text'} /></span>
                : <input {...props} className={field.key === 'name' ? 'lf-input lf-input--display' : 'lf-input'} type={field.type ?? 'text'} />}
            {error && <p id={`${id}-error`} className="lf-error" role="alert"><Icon name="alert" />{error}</p>}
            {field.key === 'website' && <p id={`${id}-hint`} className="lf-hint">
              A blog, personal site, or another portfolio.
            </p>}
            {field.key === 'about' && <ul id={`${id}-prompts`} className="lf-prompts" aria-label="Writing prompts">
              <li>What kind of problems do you like solving?</li>
              <li>Who uses what you build?</li>
              <li>What are you learning or exploring now?</li>
            </ul>}
          </div>
        );
      })}
      {personal.status === 'loading' && <p role="status" className="lf-sync-line lf-hint">
        <span className="lf-signal-dot" data-active="true" />Loading your draft…
      </p>}
      {personal.status === 'error' && <div className="lf-callout" data-tone="danger">
        <Icon name="alert" />
        <div className="lf-callout-body">
          <p role="alert">Could not load your draft.</p>
          <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={personal.reload}>Retry loading</button>
        </div>
      </div>}
      <SyncStatus state={autosave.status as 'idle' | 'saving' | 'saved' | 'error'}
        saving="Saving draft…" saved="Draft saved."
        error="Could not save your draft. Your edits are still here."
        retryLabel="Retry save" onRetry={autosave.retry} />
    </div>
  );
}
