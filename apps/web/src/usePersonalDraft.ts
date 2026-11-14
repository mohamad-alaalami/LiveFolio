import { useEffect, useState } from 'react';

const path = '/api/portfolio/draft/personal';
type Fields = Record<string, string>;

export function usePersonalDraft(accessToken?: string) {
  const [fields, setFields] = useState<Fields>({});
  const [draft, setDraft] = useState<Fields>({});
  const [pending, setPending] = useState<Fields>();
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!accessToken) return;
    const request = new AbortController();
    fetch(path, {
      headers: { Authorization: `Bearer ${accessToken}` },
      signal: request.signal,
      cache: 'no-store',
    }).then(async response => {
      if (!response.ok) throw new Error();
      const loaded: Fields = await response.json();
      if (request.signal.aborted) return;
      setFields(loaded);
      setDraft(loaded);
      setStatus('ready');
    }).catch(() => {
      if (!request.signal.aborted) setStatus('error');
    });
    return () => request.abort();
  }, [accessToken, attempt]);

  function edit(key: string, value: string, valid: boolean) {
    setFields(previous => ({ ...previous, [key]: value }));
    if (valid) {
      setDraft(previous => ({ ...previous, [key]: value.trim() }));
      setPending(previous => ({ ...previous, [key]: value.trim() }));
    }
  }

  async function save(patch: Fields) {
    const response = await fetch(path, {
      method: 'PATCH',
      headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
    if (!response.ok) throw new Error();
    setPending(current => {
      const remaining = Object.fromEntries(Object.entries(current ?? {}).filter(([key, value]) => patch[key] !== value));
      return Object.keys(remaining).length ? remaining : undefined;
    });
  }

  return { fields, draft, status, pending, edit, save, reload: () => {
    setStatus('loading');
    setAttempt(previous => previous + 1);
  } };
}
