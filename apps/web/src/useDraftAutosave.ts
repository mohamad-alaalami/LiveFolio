import { useEffect, useEffectEvent, useState } from 'react';

export function useDraftAutosave<T>(pending: T | undefined, save: (value: T) => Promise<void>) {
  const [status, setStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [saved, setSaved] = useState<T>();
  const [attempt, setAttempt] = useState(0);
  const persist = useEffectEvent(save);

  useEffect(() => {
    if (pending === undefined || pending === saved || status === 'saving' || status === 'error') return;
    const timeout = window.setTimeout(() => {
      setStatus('saving');
      persist(pending).then(() => {
        setSaved(pending);
        setStatus('saved');
      }, () => setStatus('error'));
    }, 700);
    return () => window.clearTimeout(timeout);
  }, [pending, saved, status, attempt]);

  return {
    status: status === 'saved' && pending !== undefined && pending !== saved ? 'idle' : status,
    retry: () => {
      setStatus('idle');
      setAttempt(value => value + 1);
    },
  };
}
