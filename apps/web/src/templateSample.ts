import type { PortfolioContent } from './PortfolioTemplate';

export const templateSample: PortfolioContent = {
  name: 'Maya Chen', title: 'Full-stack developer',
  about: 'I build thoughtful digital products that make complex work feel simple. My focus is on clear interfaces, reliable APIs, and tools that people enjoy using.',
  email: 'maya@example.com',
  projects: [
    { id: 'orbit', name: 'Orbit', description: 'A planning workspace that helps small teams see what is moving and what comes next.' },
    { id: 'atlas', name: 'Atlas', description: 'An interactive way to explore public data through maps and simple visual stories.' },
  ],
  experience: [
    { name: 'Software engineer', organization: 'Northstar Studio', start: '2023', end: 'Present', description: 'Built tools and APIs for collaborative work.' },
    { name: 'Frontend developer', organization: 'Fieldnote', start: '2021', end: '2023', description: 'Shipped accessible web interfaces.' },
  ],
  education: [{ name: 'Computer Science', organization: 'University' }],
  skills: [{ name: 'React' }, { name: 'TypeScript' }, { name: 'Python' }, { name: 'AWS' }],
};
