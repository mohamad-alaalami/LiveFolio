import type { IconName } from '../ui/Icon';

export const sections = [
  'Template', 'Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Chatbot',
] as const;

export type Section = typeof sections[number];

// The app header renders an empty element with this ID on the editor route. The studio
// fills it (title, save status, Publish) through a portal, so the editor needs no extra rows.
export const studioHeaderSlotId = 'lf-studio-header';

// The open section lives in the URL (?section=projects) so a reload returns to it.
export function sectionFromSearch(search: string): Section {
  const value = new URLSearchParams(search).get('section')?.toLowerCase();
  return sections.find(item => item.toLowerCase() === value) ?? 'Template';
}

// The studio groups sections by the story they tell rather than résumé order.
export const sectionGroups: { label: string; items: Section[] }[] = [
  { label: 'Design', items: ['Template'] },
  { label: 'Identity', items: ['Profile', 'About', 'Links'] },
  { label: 'Work', items: ['Projects', 'Skills'] },
  { label: 'Journey', items: ['Experience', 'Education'] },
  { label: 'Visitors', items: ['Chatbot'] },
];

export const sectionMeta: Record<Section, { icon: IconName; description: string }> = {
  Profile: { icon: 'profile', description: 'The first thing visitors see. Lead with your name, a clear title, and a portrait.' },
  About: { icon: 'about', description: 'A few sentences in your own voice: what you build, and why it matters to you.' },
  Links: { icon: 'links', description: 'Where people can reach you and see more of your work.' },
  Projects: { icon: 'projects', description: 'Your strongest work, front and center. Add images or demo videos, and make projects live so visitors can run them.' },
  Skills: { icon: 'skills', description: 'The tools and practices you work with most.' },
  Experience: { icon: 'experience', description: 'Roles that shaped how you build.' },
  Education: { icon: 'education', description: 'Degrees, programs, and courses worth mentioning.' },
  Template: { icon: 'template', description: 'How your portfolio is laid out when it is published.' },
  Chatbot: { icon: 'chat', description: 'An AI assistant on your published portfolio that answers visitors’ questions about your work.' },
};
