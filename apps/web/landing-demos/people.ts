import type { PortfolioContent } from '../src/PortfolioTemplate';
import { templateSample } from '../src/templateSample';

// The three people filmed for the landing page. Media URLs must be absolute (the templates
// only show http(s) media), so they are built from the recording server's origin.
export type PersonId = 'joe' | 'omar' | 'rami';
// `inline`: the live app runs in a window inside the portfolio itself, instead of the
// visitor opening the project's own page and launching it.
export type Person = { app?: string; inline?: boolean; content: (origin: string) => PortfolioContent };

const out = (origin: string, file: string) => `${origin}/landing-demos/out/${file}`;

export const people: Record<PersonId, Person> = {
  joe: {
    app: '/landing-demos/apps/taskline.html?compact',
    inline: true,
    content: origin => ({
      ...templateSample,
      template: 'bold',
      github: 'https://github.com/',
      projects: [
        { id: 'taskline', name: 'Taskline', kind: 'live', canLaunch: true,
          description: 'A task board for small teams: plan the week, move work forward, and see what is blocked at a glance.',
          repositoryUrl: 'https://github.com/', screenshotUrl: out(origin, 'taskline.png') },
        { id: 'menu-board', name: 'Menu Board',
          description: 'Digital menus for restaurants, updated from a phone and shown on a QR code at every table.' },
        { id: 'fuel-watch', name: 'Fuel Watch',
          description: 'Tracks official fuel prices and sends a message the moment they change.' },
      ],
    }),
  },
  omar: {
    app: '/landing-demos/apps/beacon.html',
    content: origin => ({
      template: 'console',
      name: 'Omar Khoury', title: 'Backend engineer',
      about: 'I design APIs and the systems under them: queues, databases, and the monitoring that tells you something broke before your users do.',
      email: 'omar@example.com', github: 'https://github.com/',
      projects: [
        { id: 'beacon', name: 'Beacon', kind: 'live', canLaunch: true,
          description: 'Uptime and latency monitor for HTTP APIs. Runs a check every minute and alerts when one fails.',
          repositoryUrl: 'https://github.com/', screenshotUrl: out(origin, 'beacon.png') },
        { id: 'ledger-api', name: 'ledger-api', repositoryUrl: 'https://github.com/',
          description: 'A double-entry bookkeeping API with idempotent writes and a full audit log.' },
        { id: 'queue-bench', name: 'queue-bench', repositoryUrl: 'https://github.com/',
          description: 'Benchmarks of SQS, Redis Streams and Postgres as job queues, with the scripts to rerun them.' },
      ],
      experience: [
        { name: 'Backend engineer', organization: 'Levant Pay', start: '2023', end: 'Present', description: 'Payments API serving two million requests a day.' },
        { name: 'Software engineering intern', organization: 'Byblos Systems', start: '2022', end: '2023', description: 'Moved nightly batch jobs to a queue.' },
      ],
      education: [{ name: 'Computer Engineering', organization: 'American University of Beirut' }],
      skills: [{ name: 'Go' }, { name: 'Python' }, { name: 'PostgreSQL' }, { name: 'Redis' }, { name: 'AWS' }, { name: 'Terraform' }],
    }),
  },
  rami: {
    content: origin => ({
      template: 'showcase',
      name: 'Rami Saad', title: 'Frontend developer',
      about: 'I build interfaces people understand on first use, and I care about the details: contrast, motion, and how a page feels on a cheap phone.',
      email: 'rami@example.com', github: 'https://github.com/', linkedin: 'https://www.linkedin.com/',
      projects: [
        { id: 'hue', name: 'Hue', videoUrl: out(origin, 'hue.mp4'), repositoryUrl: 'https://github.com/',
          description: 'A colour palette generator that checks text contrast while you build, so every palette stays readable.' },
        { id: 'campus-map', name: 'Campus Map', repositoryUrl: 'https://github.com/',
          description: 'Indoor maps for a university campus, with step-by-step routes between classrooms.' },
        { id: 'type-scale', name: 'Type Scale', repositoryUrl: 'https://github.com/',
          description: 'Pick a base size and a ratio, preview the scale on real content, and copy the CSS.' },
      ],
      experience: [
        { name: 'Frontend developer', organization: 'Studio Nour', start: '2023', end: 'Present', description: 'Design systems and marketing sites.' },
        { name: 'UI design intern', organization: 'Mosaic Agency', start: '2022', end: '2023' },
      ],
      education: [{ name: 'Graphic Design', organization: 'Lebanese Academy of Fine Arts' }],
      skills: [{ name: 'React' }, { name: 'TypeScript' }, { name: 'CSS' }, { name: 'Figma' }, { name: 'Accessibility' }],
    }),
  },
};
