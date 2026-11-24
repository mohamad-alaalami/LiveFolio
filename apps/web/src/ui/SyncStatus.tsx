import React from 'react';
import { Icon } from './Icon';

type State = 'idle' | 'saving' | 'saved' | 'error';

// One status vocabulary for every autosave in the studio. The status region is
// always mounted so screen readers announce changes reliably.
export function SyncStatus({ state, saving, saved, error, retryLabel, onRetry }: {
  state: State;
  saving: string;
  saved: string;
  error: string;
  retryLabel: string;
  onRetry: () => void;
}) {
  return (
    <div className="lf-sync" data-state={state}>
      <p role="status" className="lf-sync-line">
        {state === 'saving' && <><span className="lf-signal-dot" data-active="true" />{saving}</>}
        {state === 'saved' && <><Icon name="check" />{saved}</>}
      </p>
      {state === 'error' && <>
        <p role="alert" className="lf-sync-line"><Icon name="alert" />{error}</p>
        <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" onClick={onRetry}>
          <Icon name="retry" size={14} />{retryLabel}
        </button>
      </>}
    </div>
  );
}
