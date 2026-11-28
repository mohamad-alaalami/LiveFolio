// Every portfolio template, in the order the picker shows them. The API accepts the
// same ids (apps/api/personal_draft.py, portfolio_entry.py).
export const templateChoices = [
  { id: 'index', name: 'Index', description: 'Text-first and editorial: a large name, numbered project rows, calm type.' },
  { id: 'showcase', name: 'Showcase', description: 'Work first: big project cards with screenshots or video and a clear Try it live button.' },
  { id: 'console', name: 'Console', description: 'Dark, with monospace details. Suits backend and infrastructure work.' },
  { id: 'bento', name: 'Bento', description: 'A grid of tiles: who you are, your featured live project, your current role and contact.' },
  { id: 'bold', name: 'Bold', description: 'Dark page, large headline, bright accents, and a featured project list.' },
] as const;

export type TemplateId = typeof templateChoices[number]['id'];

// Anything unknown (a retired template, a missing value) shows as Index.
export function templateId(value?: string | null): TemplateId {
  return templateChoices.find(choice => choice.id === value)?.id ?? 'index';
}

// Templates whose pages, project pages included, are dark.
export function darkTemplate(value?: string | null) {
  return ['bold', 'console'].includes(templateId(value));
}
