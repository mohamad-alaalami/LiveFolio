import type { IconName } from '../ui/Icon';

export const sections = [
  'Profile', 'About', 'Education', 'Experience', 'Projects', 'Skills', 'Links', 'Template',
] as const;

export type Section = typeof sections[number];

// The studio groups sections by the story they tell rather than résumé order.
export const sectionGroups: { label: string; items: Section[] }[] = [
  { label: 'Identity', items: ['Profile', 'About', 'Links'] },
  { label: 'Work', items: ['Projects', 'Skills'] },
  { label: 'Journey', items: ['Experience', 'Education'] },
  { label: 'Design', items: ['Template'] },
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
};
