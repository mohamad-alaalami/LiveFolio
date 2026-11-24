import React, { useId, useState } from 'react';
import { Icon } from '../ui/Icon';
import type { Section } from './sections';
import type { portfolioGuide } from './guide';

// Contextual next steps. On wide screens it sits in the rail; on narrower
// screens it collapses into a toggle above the editor.
export function StudioGuide({ guide, ready, onNavigate }: {
  guide: ReturnType<typeof portfolioGuide>;
  ready: boolean;
  onNavigate: (section: Section) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const id = useId();
  const { done, total, suggestions } = guide;
  const progress = ready ? `${done} of ${total}` : '';

  return (
    <section className="lf-guide" aria-labelledby={`${id}-title`} data-expanded={expanded}>
      <div className="lf-guide-head">
        <h2 id={`${id}-title`} className="lf-guide-title">Next steps</h2>
        {ready && <span className="lf-guide-count">{progress}</span>}
      </div>
      <button type="button" className="lf-guide-toggle" aria-expanded={expanded} aria-controls={`${id}-body`}
        onClick={() => setExpanded(value => !value)}>
        <span className="lf-signal-dot" data-active={!ready} />
        <span className="lf-guide-toggle-label">Next steps</span>
        {ready && <span className="lf-guide-count">{progress}</span>}
        <Icon name="down" className="lf-guide-chevron" />
      </button>
      <div className="lf-guide-meter" aria-hidden="true">
        {Array.from({ length: ready ? total : 6 }, (_, index) => (
          <span key={index} data-done={ready && index < done} />
        ))}
      </div>
      <div id={`${id}-body`} className="lf-guide-body">
        {!ready ? (
          <p className="lf-guide-status"><span className="lf-signal-dot" data-active="true" />Reviewing your draft…</p>
        ) : suggestions.length === 0 ? (
          <p className="lf-guide-status"><Icon name="check" />The essentials are in place. Check the preview, then publish when you are ready.</p>
        ) : (
          <ul className="lf-guide-list">
            {suggestions.slice(0, 3).map(suggestion => (
              <li key={suggestion.id}>
                <button type="button" className="lf-guide-item" aria-labelledby={`${id}-${suggestion.id}`}
                  aria-describedby={`${id}-${suggestion.id}-detail`}
                  onClick={() => { onNavigate(suggestion.section); setExpanded(false); }}>
                  <span id={`${id}-${suggestion.id}`} className="lf-guide-item-title">{suggestion.title}</span>
                  <span id={`${id}-${suggestion.id}-detail`} className="lf-guide-item-detail">{suggestion.detail}</span>
                  <Icon name="right" className="lf-guide-item-go" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {ready && <p className="lf-guide-note">Based on what is in your draft right now.</p>}
      </div>
    </section>
  );
}
