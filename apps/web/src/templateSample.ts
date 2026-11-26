import type { PortfolioContent } from './PortfolioTemplate';

export const templateSample: PortfolioContent = {
  name: 'Your name', title: 'Your role', about: 'A short introduction about your work.',
  projects: [{ id: 'sample', name: 'Featured project', description: 'What you built and why it matters.' }],
  experience: [{ name: 'Your experience', organization: 'Where you worked' }],
  education: [{ name: 'Your education' }], skills: [{ name: 'Your skills' }],
};
