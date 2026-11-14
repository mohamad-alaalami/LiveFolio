import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { checkHealth } from './health.js';
import './style.css';

function App() {
  const [status, setStatus] = useState('Checking API…');

  useEffect(() => {
    const request = new AbortController();
    checkHealth(fetch, request.signal).then(
      () => setStatus('API is online.'),
      () => {
        if (!request.signal.aborted) setStatus('API is unavailable.');
      },
    );
    return () => request.abort();
  }, []);

  return (
    <main>
      <h1>LiveFolio</h1>
      <p role="status">{status}</p>
    </main>
  );
}

createRoot(document.getElementById('root')).render(<App />);
