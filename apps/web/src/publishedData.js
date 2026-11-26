// Where a published portfolio's content comes from, and how publishing progress reads.

// In AWS the build sets VITE_PUBLISHED_BASE (for example "/published"): a portfolio is a
// static file served by the CDN and the backend is not involved. Without it (local
// development) the page reads the same content from the API.
export function portfolioDataUrl(label, base = '') {
  const name = encodeURIComponent(label);
  const prefix = String(base || '').replace(/\/+$/, '');
  return prefix ? `${prefix}/${name}/site.json` : '/api/public/portfolios/' + name;
}

const buildLabels = {
  SUBMITTING: 'waiting to start', QUEUED: 'queued', VALIDATING: 'checking the repository',
  BUILDING: 'building', READY: 'ready', FAILED: 'failed',
};

// One plain sentence for what a publish is doing right now.
export function progressText(job) {
  if (job.state === 'PENDING') return 'Preparing to publish…';
  const waiting = job.projects.filter(project => !['READY', 'FAILED'].includes(project.state));
  if (job.state === 'BUILDING' && waiting.length > 0) {
    const done = job.projects.length - waiting.length;
    return `Building your live projects (${done} of ${job.projects.length} finished): ` +
      waiting.map(project => `${project.name} ${buildLabels[project.state] ?? 'in progress'}`).join(', ') + '…';
  }
  return 'Publishing your portfolio…';
}
