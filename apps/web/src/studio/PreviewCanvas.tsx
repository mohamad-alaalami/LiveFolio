import React, { useState, type ReactNode } from 'react';
import { Icon } from '../ui/Icon';

// The canvas simulates the published page: the same backdrop, card width and
// type sizes, computed against the frame width instead of the window width,
// so "Phone" shows what a visitor on a phone will see.
export function PreviewCanvas({ address, empty, revision, children }: {
  address: string;
  empty: boolean;
  revision: string;
  children: ReactNode;
}) {
  const [device, setDevice] = useState<'full' | 'phone'>('full');

  return (
    <section id="portfolio-preview" className="lf-canvas" aria-labelledby="preview-heading" tabIndex={-1}>
      <div className="lf-canvas-toolbar">
        <h2 id="preview-heading" className="lf-canvas-title">
          <span className="lf-signal-dot" />Live preview
        </h2>
        <div className="lf-segmented" role="group" aria-label="Preview width">
          <button type="button" aria-pressed={device === 'full'} onClick={() => setDevice('full')}>
            <Icon name="monitor" size={14} />Full width
          </button>
          <button type="button" aria-pressed={device === 'phone'} onClick={() => setDevice('phone')}>
            <Icon name="phone" size={14} />Phone
          </button>
        </div>
      </div>
      <div className="lf-canvas-stage">
        <div className="lf-device" data-device={device}>
          <div className="lf-device-bar">
            <Icon name="lock" size={12} />
            <span className="lf-device-address" translate="no">{address}</span>
            <span key={revision} className="lf-device-refresh" aria-hidden="true" />
          </div>
          <div className="lf-device-viewport lf-legacy-context">
            {empty && (
              <p className="lf-canvas-empty">
                <span className="lf-signal-dot" data-active="true" />
                Add a name and bio to start your preview.
              </p>
            )}
            <div className="lf-canvas-page">{children}</div>
          </div>
        </div>
      </div>
    </section>
  );
}

// Small, stable fingerprint so the refresh signal replays when content changes.
export function contentRevision(value: unknown) {
  const text = JSON.stringify(value) ?? '';
  let hash = 5381;
  for (let index = 0; index < text.length; index++) hash = ((hash << 5) + hash + text.charCodeAt(index)) | 0;
  return (hash >>> 0).toString(36);
}
