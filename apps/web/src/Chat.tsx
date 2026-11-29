// "Ask about me": the visitor's chat bubble on a published portfolio, and the same
// conversation view the owner uses to test it in the editor. Answers come from the
// backend (apps/api/chatbot.py); this file only keeps the conversation on screen.
import React, { useEffect, useId, useRef, useState } from 'react';
import { mediaUrl, type PortfolioContent } from './portfolioContent';

type Message = { role: 'visitor' | 'assistant'; text: string; unanswered?: boolean };

const VISITOR_KEY = 'livefolio:chat-visitor:v1';
function visitorId() {
  try {
    const saved = localStorage.getItem(VISITOR_KEY);
    if (saved) return saved;
    const created = crypto.randomUUID();
    localStorage.setItem(VISITOR_KEY, created);
    return created;
  } catch {
    return 'anonymous-visitor';
  }
}

// The conversation itself: messages, suggestions, input. `ask` sends one question.
export function Conversation({ firstName, email, ask, placeholder }: {
  firstName: string;
  email?: string;
  ask: (question: string, history: Message[]) => Promise<{ answer: string; answered: boolean }>;
  placeholder?: string;
}) {
  const [messages, setMessages] = useState<Message[]>([
    { role: 'assistant', text: `Hi! I’m ${firstName}’s AI assistant. Ask me about ${firstName}’s work, projects or experience.` },
  ]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLOListElement>(null);
  const inputId = useId();
  const suggestions = [`What has ${firstName} built?`, `What is ${firstName} best at?`, `How can I contact ${firstName}?`];

  useEffect(() => { list.current?.lastElementChild?.scrollIntoView({ block: 'nearest' }); }, [messages, busy]);

  async function send(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const history = messages.slice(1).slice(-6);
    setMessages(current => [...current, { role: 'visitor', text: question }]);
    setDraft('');
    setBusy(true);
    try {
      const reply = await ask(question.slice(0, 500), history);
      setMessages(current => [...current, { role: 'assistant', text: reply.answer, unanswered: !reply.answered }]);
    } catch (error) {
      setMessages(current => [...current, { role: 'assistant', unanswered: true,
        text: error instanceof Error && error.message ? error.message : 'Something went wrong. Try again in a minute.' }]);
    } finally { setBusy(false); }
  }

  return <div className="chat-conversation">
    <ol ref={list} className="chat-messages" aria-live="polite">
      {messages.map((message, index) => <li key={index} className={`chat-message chat-message--${message.role}`}>
        <p>{message.text}</p>
        {message.unanswered && email && <p className="chat-contact">Email {firstName}: <a href={`mailto:${email}`}>{email}</a></p>}
      </li>)}
      {busy && <li className="chat-message chat-message--assistant chat-typing" aria-label="The assistant is typing"><span /><span /><span /></li>}
    </ol>
    {messages.length === 1 && <div className="chat-suggestions">
      {suggestions.map(text => <button key={text} type="button" onClick={() => void send(text)}>{text}</button>)}
    </div>}
    <form className="chat-input" onSubmit={event => { event.preventDefault(); void send(draft); }}>
      <label htmlFor={inputId} className="chat-visually-hidden">Your question</label>
      <input id={inputId} value={draft} maxLength={500} autoComplete="off" placeholder={placeholder ?? `Ask about ${firstName}…`}
        onChange={event => setDraft(event.target.value)} />
      <button type="submit" disabled={busy || !draft.trim()}>Send</button>
    </form>
  </div>;
}

// The floating "Ask about Joe" bubble on every page of a published portfolio.
export function ChatWidget({ label, content }: { label: string; content: PortfolioContent }) {
  const [status, setStatus] = useState<{ enabled: boolean; firstName?: string }>();
  const [open, setOpen] = useState(false);
  const panelId = useId();

  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/public/portfolios/${encodeURIComponent(label)}/chatbot`, { signal: controller.signal, cache: 'no-store' })
      .then(response => response.ok ? response.json() : { enabled: false })
      .then(value => { if (!controller.signal.aborted) setStatus(value); })
      .catch(() => undefined);
    return () => controller.abort();
  }, [label]);

  if (!status?.enabled) return null;
  const firstName = status.firstName || content.name?.trim().split(/\s+/)[0] || 'the owner';
  const portrait = mediaUrl(content.portraitUrl);
  const avatar = portrait ? <img src={portrait} alt="" /> : <span aria-hidden="true">{firstName.charAt(0).toUpperCase()}</span>;

  async function ask(question: string, history: Message[]) {
    const response = await fetch(`/api/public/portfolios/${encodeURIComponent(label)}/ask`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history: history.map(({ role, text }) => ({ role, text: text.slice(0, 1000) })), visitorId: visitorId() }),
    });
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.error?.message || 'The assistant is taking a break. Try again in a minute.');
    return body;
  }

  return <div className="chat-widget">
    {open && <section id={panelId} className="chat-panel" role="dialog" aria-label={`Ask about ${firstName}`}>
      <header>
        <span className="chat-avatar">{avatar}</span>
        <div><strong>{firstName}’s AI assistant</strong><span>Answers come from {firstName}’s portfolio and can be wrong.</span></div>
        <button type="button" className="chat-close" aria-label="Close chat" onClick={() => setOpen(false)}>×</button>
      </header>
      <Conversation firstName={firstName} email={content.email?.trim() || undefined} ask={ask} />
    </section>}
    <button type="button" className="chat-bubble" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(value => !value)}>
      <span className="chat-avatar">{avatar}</span>{open ? 'Close' : `Ask about ${firstName}`}
    </button>
  </div>;
}
