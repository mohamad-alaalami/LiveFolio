import React, { type ReactNode } from 'react';

// A small, consistent stroke icon set (24px grid, 1.75 stroke). Icons are
// always decorative here: the adjacent text or aria-label carries meaning.
const paths = {
  chat: <path d="M5 5.5h14a1.5 1.5 0 0 1 1.5 1.5v8.5a1.5 1.5 0 0 1-1.5 1.5h-7l-4 3v-3H5a1.5 1.5 0 0 1-1.5-1.5V7A1.5 1.5 0 0 1 5 5.5z" />,
  profile: <><circle cx="12" cy="8" r="3.75" /><path d="M4.5 20.25a7.5 7.5 0 0 1 15 0" /></>,
  about: <><path d="M5 6.5h14M5 11h14M5 15.5h8" /><path d="m16 18.5 1.5-3 3-1.5-3-1.5" /></>,
  links: <><path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1" /><path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" /></>,
  projects: <><rect x="3.5" y="4.5" width="17" height="15" rx="2.5" /><path d="M3.5 9h17" /><path d="M7 6.75h.01M9.5 6.75h.01" /></>,
  skills: <><path d="m12 3.5 2.4 4.9 5.35.78-3.87 3.77.91 5.33L12 15.76l-4.79 2.52.91-5.33-3.87-3.77 5.35-.78z" /></>,
  experience: <><rect x="3.5" y="7.5" width="17" height="12" rx="2.5" /><path d="M8.5 7.5V6a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v1.5M3.5 12.5h17" /></>,
  education: <><path d="m2.5 9 9.5-4.5L21.5 9 12 13.5z" /><path d="M6.5 11v4.5c0 1.4 2.46 2.75 5.5 2.75s5.5-1.35 5.5-2.75V11M21.5 9v5" /></>,
  template: <><rect x="3.5" y="4" width="17" height="16" rx="2.5" /><path d="M3.5 9.5h17M10 9.5V20" /></>,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  alert: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.75v5M12 16.25h.01" /></>,
  retry: <><path d="M4.5 12a7.5 7.5 0 0 1 12.8-5.3L19.5 9" /><path d="M19.5 4.5V9H15" /><path d="M19.5 12a7.5 7.5 0 0 1-12.8 5.3L4.5 15" /><path d="M4.5 19.5V15H9" /></>,
  upload: <><path d="M12 15.5V4.5M7.5 9 12 4.5 16.5 9" /><path d="M4.5 15v2.5a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V15" /></>,
  image: <><rect x="3.5" y="4.5" width="17" height="15" rx="2.5" /><circle cx="9" cy="10" r="1.75" /><path d="m20.5 15.5-4.5-4.5-8.5 8.5" /></>,
  video: <><rect x="3.5" y="6" width="12.5" height="12" rx="2.5" /><path d="m16 10.5 4.5-2.75v8.5L16 13.5" /></>,
  trash: <><path d="M4.5 7h15M10 11v6M14 11v6" /><path d="M6 7l1 11.5a2 2 0 0 0 2 1.5h6a2 2 0 0 0 2-1.5L18 7M9.5 7V5a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2" /></>,
  up: <path d="m6.5 14.5 5.5-5.5 5.5 5.5" />,
  down: <path d="m6.5 9.5 5.5 5.5 5.5-5.5" />,
  left: <path d="m14.5 6.5-5.5 5.5 5.5 5.5" />,
  right: <path d="m9.5 6.5 5.5 5.5-5.5 5.5" />,
  plus: <path d="M12 5v14M5 12h14" />,
  close: <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />,
  mail: <><rect x="3.5" y="5.5" width="17" height="13" rx="2.5" /><path d="m4 7 8 6 8-6" /></>,
  globe: <><circle cx="12" cy="12" r="8.5" /><path d="M3.5 12h17M12 3.5c2.3 2.4 3.4 5.2 3.4 8.5s-1.1 6.1-3.4 8.5c-2.3-2.4-3.4-5.2-3.4-8.5S9.7 5.9 12 3.5z" /></>,
  github: <path d="M9 19.5c-4 1.25-4-2-5.5-2.5M14.5 21.5v-3.4a3 3 0 0 0-.85-2.3c2.8-.3 5.75-1.38 5.75-6.2a4.8 4.8 0 0 0-1.3-3.32 4.46 4.46 0 0 0-.08-3.3s-1.07-.34-3.5 1.3a12 12 0 0 0-6.25 0C5.84 2.64 4.77 2.98 4.77 2.98a4.46 4.46 0 0 0-.08 3.3A4.8 4.8 0 0 0 3.4 9.6c0 4.8 2.93 5.88 5.73 6.2A3 3 0 0 0 8.3 18.1v3.4" />,
  linkedin: <><rect x="3.5" y="3.5" width="17" height="17" rx="3" /><path d="M8 10.5v6M8 7.5h.01M11.5 16.5v-3.75a2.25 2.25 0 0 1 4.5 0v3.75M11.5 10.5v6" /></>,
  lock: <><rect x="5.5" y="10.5" width="13" height="9.5" rx="2" /><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" /></>,
  monitor: <><rect x="3" y="4.5" width="18" height="12" rx="2" /><path d="M9 20h6M12 16.5V20" /></>,
  phone: <><rect x="7" y="3" width="10" height="18" rx="2.5" /><path d="M11 17.5h2" /></>,
  container: <><path d="M12 3.5 20 8v8l-8 4.5L4 16V8z" /><path d="M4 8l8 4.5L20 8M12 12.5v8" /></>,
  branch: <><circle cx="6.5" cy="6" r="2" /><circle cx="6.5" cy="18" r="2" /><circle cx="17.5" cy="8" r="2" /><path d="M6.5 8v8M17.5 10c0 4-5 3.5-9.2 6.6" /></>,
  edit: <><path d="M4.5 19.5h4l10-10a2.83 2.83 0 0 0-4-4l-10 10z" /><path d="m13 7 4 4" /></>,
  sliders: <><path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></>,
  compass: <><circle cx="12" cy="12" r="8.5" /><path d="m15.5 8.5-2 5-5 2 2-5z" /></>,
  play: <path d="M8 5.5v13l10.5-6.5z" />,
  overview: <><rect x="3.5" y="3.5" width="7" height="8" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="5" rx="1.5" /><rect x="13.5" y="11.5" width="7" height="9" rx="1.5" /><rect x="3.5" y="14.5" width="7" height="6" rx="1.5" /></>,
  users: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20a6.5 6.5 0 0 1 13 0" /><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.2a6.5 6.5 0 0 1 3.5 5.8" /></>,
  server: <><rect x="3.5" y="4" width="17" height="7" rx="2" /><rect x="3.5" y="13" width="17" height="7" rx="2" /><path d="M7 7.5h.01M7 16.5h.01" /></>,
  activity: <path d="M3 12h4l3-8 4 16 3-8h4" />,
  search: <><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.35-4.35" /></>,
  logout: <><path d="M14.5 4.5h3a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-3" /><path d="M10 16.5 5.5 12 10 7.5M5.5 12h10" /></>,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof paths;

export function Icon({ name, size = 16, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg className={className ? `lf-icon ${className}` : 'lf-icon'} width={size} height={size} viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false">
      {paths[name]}
    </svg>
  );
}

export function BrandMark({ size = 28 }: { size?: number }) {
  // A folio page with a heartbeat across it: a portfolio that is live. Same drawing as public/favicon.svg.
  return (
    <svg className="lf-brand-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="9" fill="#d8f35d" />
      <rect x="8.5" y="7" width="15" height="18" rx="2.5" fill="#251534" />
      <path d="M8.5 16.5h3.3l2.1-4.6 3.5 8.2 2.1-3.6h4" fill="none" stroke="#d8f35d" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
