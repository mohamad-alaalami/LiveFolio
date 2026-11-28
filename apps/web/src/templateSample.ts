import type { PortfolioContent } from './PortfolioTemplate';

// The filled example in the editor. Joe Haidar is also the person in the landing page's
// hero video (landing-demos/people.ts), so the two stay recognisably the same portfolio.
export const templateSample: PortfolioContent = {
  name: 'Joe Haidar', title: 'Full-stack developer',
  about: 'I build web apps end to end, from the database schema to the last button. Lately I work on tools that help small teams plan their week and ship on time.',
  email: 'joe@example.com',
  projects: [
    { id: 'taskline', name: 'Taskline', description: 'A task board for small teams: plan the week, move work forward, and see what is blocked at a glance.' },
    { id: 'menu-board', name: 'Menu Board', description: 'Digital menus for restaurants, updated from a phone and shown on a QR code at every table.' },
  ],
  experience: [
    { name: 'Full-stack developer', organization: 'Cedar Labs', start: '2024', end: 'Present', description: 'Built the booking product used by 40 clinics.' },
    { name: 'Web developer', organization: 'Souk Digital', start: '2022', end: '2024', description: 'Shipped online stores for local shops.' },
  ],
  education: [{ name: 'Computer Science', organization: 'Lebanese American University' }],
  skills: [{ name: 'React' }, { name: 'TypeScript' }, { name: 'FastAPI' }, { name: 'PostgreSQL' }, { name: 'Docker' }],
};
