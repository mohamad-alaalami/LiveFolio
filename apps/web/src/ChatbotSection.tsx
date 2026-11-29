// The editor's Chatbot section: switch, private notes, resume, READMEs, a test chat and
// what visitors asked. Everything here is private to the owner.
import React, { useEffect, useState } from 'react';
import { Conversation } from './Chat';
import { Icon } from './ui/Icon';

type Settings = {
  enabled: boolean; notes: string; hasResume: boolean; resumeName?: string | null;
  readmeCount: number; readmesAt?: string | null; available: boolean;
};
type Question = { askedAt: string; question: string; answered: boolean };

export function ChatbotSection({ accessToken, firstName }: { accessToken?: string; firstName: string }) {
  const [settings, setSettings] = useState<Settings>();
  const [notes, setNotes] = useState('');
  const [questions, setQuestions] = useState<Question[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const auth = { Authorization: `Bearer ${accessToken}` };

  async function call(path: string, init: RequestInit = {}, label = '') {
    setBusy(label); setError('');
    try {
      const response = await fetch('/api/portfolio/chatbot' + path, { ...init, headers: { ...auth, ...(init.headers ?? {}) } });
      const body = await response.json().catch(() => null);
      if (!response.ok) { setError(body?.error?.message || 'That didn’t work. Try again.'); return null; }
      return body;
    } catch {
      setError('Couldn’t reach the server. Try again.');
      return null;
    } finally { setBusy(''); }
  }

  useEffect(() => {
    if (!accessToken) return;
    void call('').then(value => { if (value) { setSettings(value); setNotes(value.notes); } });
    void call('/questions').then(value => value && setQuestions(value.questions));
  }, [accessToken]);  // eslint-disable-line react-hooks/exhaustive-deps

  async function save(enabled: boolean, nextNotes = notes) {
    const value = await call('', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled, notes: nextNotes }) }, 'save');
    if (value) setSettings(value);
  }

  async function uploadResume(file: File) {
    if (file.type !== 'application/pdf') { setError('Choose a PDF file.'); return; }
    const value = await call('/resume', { method: 'POST', body: file,
      headers: { 'Content-Type': 'application/pdf', 'X-File-Name': file.name.replace(/[^\w .()-]/g, '') } }, 'resume');
    if (value) setSettings(value);
  }

  if (!settings) return <p className="lf-hint" role="status">{error || 'Loading the chatbot settings…'}</p>;
  if (!settings.available) return <p className="lf-hint">The chatbot isn’t available on this server.</p>;

  const unanswered = questions.filter(question => !question.answered);
  return <div className="lf-chatbot">
    <label className="lf-chatbot-switch">
      <input type="checkbox" checked={settings.enabled} disabled={busy === 'save'} onChange={event => void save(event.target.checked)} />
      <span><strong>Show “Ask about {firstName}” on my published portfolio</strong>
        <span className="lf-hint">An AI assistant answers visitors from your published portfolio, your project READMEs, your notes and your resume. Up to 20 questions per visitor and 300 per day.</span></span>
    </label>

    <label className="lf-field"><span className="lf-label">Private notes for the assistant</span>
      <textarea className="lf-textarea" rows={4} maxLength={2000} value={notes} onChange={event => setNotes(event.target.value)}
        onBlur={() => notes !== settings.notes && void save(settings.enabled, notes)}
        placeholder="For example: Open to backend internships from June. Don’t discuss salary. Friendly, short answers." />
      <span className="lf-hint">Only the assistant reads these, as instructions. Visitors never see them word for word.</span></label>

    <div className="lf-field"><span className="lf-label">Resume</span>
      <div className="lf-chatbot-row">
        <span>{settings.hasResume ? <>Using <strong>{settings.resumeName || 'your resume'}</strong></> : 'No resume added'}</span>
        <label className="lf-btn lf-btn--secondary lf-btn--sm lf-file" aria-disabled={busy === 'resume'}>
          <Icon name="upload" size={14} />{busy === 'resume' ? 'Reading…' : settings.hasResume ? 'Replace' : 'Add resume'}
          <input type="file" accept="application/pdf" disabled={busy === 'resume'}
            onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void uploadResume(file); }} />
        </label>
        {settings.hasResume && <button type="button" className="lf-btn lf-btn--danger lf-btn--sm"
          onClick={() => void call('/resume', { method: 'DELETE' }, 'resume').then(value => value && setSettings(value))}>Remove</button>}
      </div>
      <span className="lf-hint">Only the text is kept, for the assistant. The file itself isn’t stored and visitors can’t download it.</span></div>

    <div className="lf-field"><span className="lf-label">Project READMEs</span>
      <div className="lf-chatbot-row">
        <span>{settings.readmeCount} {settings.readmeCount === 1 ? 'README' : 'READMEs'} read
          {settings.readmesAt ? `, ${new Date(settings.readmesAt).toLocaleDateString()}` : ''}</span>
        <button type="button" className="lf-btn lf-btn--secondary lf-btn--sm" disabled={busy === 'readmes'}
          onClick={() => void call('/readmes', { method: 'POST' }, 'readmes').then(value => value && setSettings(value))}>
          {busy === 'readmes' ? 'Reading…' : 'Refresh now'}</button>
      </div>
      <span className="lf-hint">Refreshed every time you publish. Private repos need GitHub connected.</span></div>

    {error && <p className="lf-error" role="alert"><Icon name="alert" />{error}</p>}

    <section className="lf-chatbot-test" aria-label="Test the assistant">
      <h3>Try it</h3>
      <p className="lf-hint">Answers exactly like the real one, from your published portfolio. Test questions aren’t counted or saved.</p>
      <Conversation firstName={firstName} ask={async (question, history) => {
        const value = await call('/test', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question, history: history.map(({ role, text }) => ({ role, text: text.slice(0, 1000) })) }) });
        if (!value) throw new Error('The assistant couldn’t answer. Try again.');
        return value;
      }} placeholder="Ask what a recruiter would ask…" />
    </section>

    <section className="lf-chatbot-questions" aria-label="What visitors asked">
      <h3>What visitors asked <span className="lf-hint">(last 30 days, anonymous)</span></h3>
      {questions.length === 0 ? <p className="lf-hint">No questions yet.</p> : <>
        {unanswered.length > 0 && <p className="lf-hint">{unanswered.length} couldn’t be answered. Adding that information to your portfolio helps.</p>}
        <ul>{questions.slice(0, 30).map((question, index) => <li key={index} data-answered={question.answered}>
          <span>{question.question}</span>
          <span className="lf-chatbot-tag">{question.answered ? 'Answered' : 'No answer'}</span>
        </li>)}</ul>
      </>}
    </section>
  </div>;
}
