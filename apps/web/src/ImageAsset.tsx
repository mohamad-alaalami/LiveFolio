import React, { useEffect, useState } from 'react';
import { portraitError } from './personalFields.js';
import { Icon } from './ui/Icon';

export function useImageAsset(path: string, accessToken?: string, loadExisting = true) {
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!accessToken || !loadExisting) return;
    const request = new AbortController();
    let objectUrl = '';
    setUrl('');
    async function load() {
      const response = await fetch(path, {
        headers: { Authorization: `Bearer ${accessToken}` },
        signal: request.signal, cache: 'no-store',
      });
      if (response.status === 404) return;
      if (!response.ok) throw new Error();
      const source = response.headers.get('Content-Type')?.includes('application/json')
        ? (await response.json()).url
        : (objectUrl = URL.createObjectURL(await response.blob()));
      if (!request.signal.aborted) setUrl(source);
      else if (objectUrl) URL.revokeObjectURL(objectUrl);
    }
    load().catch(() => {
      if (!request.signal.aborted) setError('Could not load the image. Try again.');
    });
    return () => {
      request.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path, accessToken, version, loadExisting]);

  async function update(file?: File, onSuccess?: () => void) {
    const invalid = file ? portraitError(file) : '';
    setError(invalid);
    if (!accessToken || invalid || busy) return;
    setBusy(true);
    try {
      const response = await fetch(path, {
        method: file ? 'PUT' : 'DELETE',
        headers: { Authorization: `Bearer ${accessToken}`, ...(file && { 'Content-Type': file.type }) },
        body: file,
      });
      if (!response.ok) {
        // The portrait check explains itself (no face, several people, unsuitable...).
        const reason = await response.json().catch(() => null);
        if (reason?.error?.code?.startsWith('portrait_') && reason.error.message) {
          setError(reason.error.message);
          return;
        }
        setError(response.status === 422 ? 'Choose a valid still image up to 16 megapixels.' :
          response.status === 503 ? 'Image storage is unavailable. Try again later.' :
          'Could not save the image. Check the file and try again.');
        return;
      }
      onSuccess?.();
      setVersion(previous => previous + 1);
    } catch {
      setError('Could not save the image. Try again.');
    } finally {
      setBusy(false);
    }
  }

  return { url, error, busy, update };
}

export function ImageUpload({ label, asset, shape = 'wide' }: {
  label: string; asset: ReturnType<typeof useImageAsset>; shape?: 'circle' | 'wide';
}) {
  const hint = React.useId();

  return <div className="lf-media-slot" data-shape={shape}>
    <div className="lf-media-preview" data-busy={asset.busy}>
      {asset.url ? <img src={asset.url} alt="" width={shape === 'circle' ? 88 : 132} height={shape === 'circle' ? 88 : 83} /> : <Icon name={shape === 'circle' ? 'profile' : 'image'} size={24} />}
    </div>
    <div className="lf-media-body">
      <div className="lf-media-actions">
        <label className="lf-btn lf-btn--secondary lf-btn--sm lf-file">
          <Icon name="upload" size={14} />{label}
          <input type="file" accept="image/jpeg,image/png,image/webp" disabled={asset.busy}
            aria-describedby={hint}
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = '';
              if (file) void asset.update(file);
            }} />
        </label>
        {asset.url && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm" disabled={asset.busy}
          onClick={() => asset.update()}>Remove image</button>}
      </div>
      <p id={hint} className="lf-hint">{shape === 'circle' ? 'A clear photo of just you, with your face visible. ' : ''}JPEG, PNG, or WebP. Up to 5 MiB.</p>
      <div className="lf-sync">
        <p role="status" className="lf-sync-line">
          {asset.busy && <><span className="lf-signal-dot" data-active="true" />Updating image…</>}
        </p>
      </div>
      {asset.error && <p className="lf-error" role="alert"><Icon name="alert" />{asset.error}</p>}
    </div>
  </div>;
}
