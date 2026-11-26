import React, { useEffect, useState, type MouseEvent } from 'react';
import { publicPortfolioUrl } from './Publication';

type Activity = {
  subdomain: string; published: boolean; totalViews: number; viewsLast30Days: number;
  totalPreviewLaunches: number;
  dailyViews: { date: string; views: number }[];
  projects: { id: string; name: string; previewLaunches: number }[];
};

export function OwnerDashboard({ token, follow }: {
  token: string; follow: (event: MouseEvent<HTMLAnchorElement>, to: string) => void;
}) {
  const [data, setData] = useState<Activity>();
  const [state, setState] = useState<'loading' | 'empty' | 'error'>('loading');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/portfolio/dashboard', {
      headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal: controller.signal,
    }).then(async response => {
      if (response.status === 404) { setState('empty'); return; }
      if (!response.ok) throw new Error();
      setData(await response.json());
    }).catch(() => { if (!controller.signal.aborted) setState('error'); });
    return () => controller.abort();
  }, [token]);

  return <main id="main" className="lf-surface lf-owner-dashboard">
    <section className="lf-admin-panel">
      <header className="lf-admin-head">
        <div><h1 className="lf-admin-title">Profile dashboard</h1>
          <p className="lf-admin-desc">Activity on your published portfolio.</p></div>
        <a className="lf-btn lf-btn--primary" href="/" onClick={event => follow(event, '/')}>Edit portfolio</a>
      </header>
      {state === 'loading' && !data && <p role="status">Loading your portfolio activity…</p>}
      {state === 'empty' && <section className="lf-admin-block"><h2 className="lf-admin-subtitle">Create your portfolio</h2>
        <p>Once you publish, visits and live preview launches appear here.</p>
        <a href="/" onClick={event => follow(event, '/')}>Create portfolio</a></section>}
      {state === 'error' && <p role="alert">Could not load your dashboard. Please refresh and try again.</p>}
      {data && <>
        <section className="lf-admin-block">
          <div className="lf-admin-block-head"><h2 className="lf-admin-subtitle">Your portfolio</h2>
            <span className="lf-admin-status" data-tone={data.published ? 'live' : 'neutral'}>
              {data.published ? 'Published' : 'Not published'}</span></div>
          {data.published ? <a className="lf-admin-link" href={publicPortfolioUrl(data.subdomain)}
            target="_blank" rel="noopener noreferrer">{publicPortfolioUrl(data.subdomain)}</a>
            : <p>Publish your portfolio to make its public page available.</p>}
        </section>
        <dl className="lf-admin-stats">
          <div><dt>Total portfolio views</dt><dd>{data.totalViews.toLocaleString()}</dd></div>
          <div><dt>Views in the last 30 days</dt><dd>{data.viewsLast30Days.toLocaleString()}</dd></div>
          <div><dt>Accepted live preview launches</dt><dd>{data.totalPreviewLaunches.toLocaleString()}</dd></div>
        </dl>
        <section className="lf-admin-block"><h2 className="lf-admin-subtitle">Views over the last 14 days</h2>
          <p>Page opens after the public portfolio loads. A refresh counts as another view.</p>
          <ol className="lf-owner-chart" aria-label="Daily portfolio views">{data.dailyViews.map(day =>
            <li key={day.date} title={`${day.date}: ${day.views} views`}>
              <span className="lf-owner-bar" style={{ height: `${Math.max(3, 100 * day.views / Math.max(1, ...data.dailyViews.map(item => item.views)))}%` }} />
              <time dateTime={day.date}>{day.date.slice(5)}</time><span>{day.views}</span>
            </li>)}</ol>
        </section>
        <section className="lf-admin-block"><h2 className="lf-admin-subtitle">Live projects</h2>
          {data.projects.length ? <ul className="lf-admin-list">{data.projects.map(project => <li className="lf-admin-row" key={project.id}>
            <span className="lf-admin-row-title">{project.name}</span>
            <span>{project.previewLaunches.toLocaleString()} accepted launches</span>
          </li>)}</ul> : <p>No live projects yet.</p>}
        </section>
        <p className="lf-admin-desc">These counts cover LiveFolio page views and preview launch requests. Requests made inside your app to its own database or external API are not included.</p>
      </>}
    </section>
  </main>;
}
