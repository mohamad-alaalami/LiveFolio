import type { Section } from './sections';

type Entry = { name: string };
type ProjectSummary = { name?: string; kind: 'regular' | 'live'; hasImage?: boolean; hasVideo?: boolean; hasDeployment?: boolean };

export type GuideInput = {
  draft: Record<string, string | undefined>;
  hasPortrait: boolean;
  skills?: Entry[];
  projects?: ProjectSummary[];
};

export type Suggestion = { id: string; section: Section; title: string; detail: string };

const bioTarget = 120;

// Deterministic guidance computed from the draft. It only reports what is
// present or missing; it never writes content on the user's behalf.
export function portfolioGuide({ draft, hasPortrait, skills, projects }: GuideInput) {
  const value = (key: string) => draft[key]?.trim() ?? '';
  const named = (projects ?? []).filter(project => project.name?.trim());
  const checks: { done: boolean; suggestion: Suggestion }[] = [
    {
      done: Boolean(value('name') && value('title')),
      suggestion: { id: 'identity', section: 'Profile', title: 'Add your name and title',
        detail: 'Visitors decide in seconds whether to keep reading.' },
    },
    {
      done: hasPortrait,
      suggestion: { id: 'portrait', section: 'Profile', title: 'Upload a portrait',
        detail: 'A face makes the page feel like yours.' },
    },
    {
      done: value('about').length >= bioTarget,
      suggestion: value('about')
        ? { id: 'bio', section: 'About', title: 'Expand your bio',
          detail: `A few more sentences helps. Aim for ${bioTarget} characters or more.` }
        : { id: 'bio', section: 'About', title: 'Write a short bio',
          detail: 'Say what you build and who you build it for.' },
    },
    {
      done: value('email') !== '' || ['website', 'github', 'linkedin'].some(key => value(key)),
      suggestion: { id: 'contact', section: 'Links', title: 'Add a way to reach you',
        detail: 'An email or GitHub link turns interest into a conversation.' },
    },
  ];

  if (projects) {
    checks.push({
      done: named.length > 0,
      suggestion: { id: 'project', section: 'Projects', title: 'Add your first project',
        detail: 'Projects carry the most weight on a portfolio.' },
    });
    const bare = named.find(project => !project.hasImage && !project.hasVideo);
    if (named.length > 0) {
      checks.push({
        done: !bare,
        suggestion: { id: 'visual', section: 'Projects', title: `Show ${bare?.name?.trim() ?? 'each project'}`,
          detail: 'An image or demo video lets visitors see the work.' },
      });
    }
    const undeployed = named.find(project => project.kind === 'live' && !project.hasDeployment);
    if (named.some(project => project.kind === 'live')) {
      checks.push({
        done: !undeployed,
        suggestion: { id: 'live', section: 'Projects', title: `Deploy ${undeployed?.name?.trim() ?? 'your live project'}`,
          detail: 'Live projects need a successful build before visitors can launch them.' },
      });
    }
  }

  if (skills) {
    checks.push({
      done: skills.filter(skill => skill.name.trim()).length >= 3,
      suggestion: { id: 'skills', section: 'Skills', title: 'List a few skills',
        detail: 'Three or more helps people place your work.' },
    });
  }

  return {
    done: checks.filter(check => check.done).length,
    total: checks.length,
    suggestions: checks.filter(check => !check.done).map(check => check.suggestion),
  };
}
