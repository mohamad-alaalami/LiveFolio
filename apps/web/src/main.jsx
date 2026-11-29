import "@fontsource-variable/dm-sans";
import "@fontsource-variable/bricolage-grotesque/standard.css";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@fontsource-variable/manrope";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/space-grotesk";
import React from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './Landing';
import { PublicPortfolio, publishedRoute } from './PublicPortfolio';
import { publicProjectUrl } from './Publication';
import './style.css';
import './project-page.css';
import './design/tokens.css';
import './design/base.css';
import './design/components.css';
import './design/shell.css';
import './design/landing.css';
import './design/entry.css';
import './design/studio.css';
import './design/editors.css';
import './design/admin.css';
import './design/bold-template.css';
import './design/templates.css';
import './design/chat.css';

// A portfolio is <name>.<VITE_PORTFOLIO_DOMAIN>, or <VITE_PORTFOLIO_SITE>/<name> without a
// domain; there the builder never loads. Older addresses (/p/<name> on the builder,
// <VITE_PORTFOLIO_SITE>/<name> once a domain is set) move to the current one.
const site = import.meta.env.VITE_PORTFOLIO_SITE;
const onPortfolioSite = Boolean(site) && window.location.origin === new URL(site).origin;
// The builder has one address (VITE_BUILDER_SITE); its other names (www, the CloudFront one)
// move there. The builder's own names are never portfolios, even under the portfolio domain.
const builder = import.meta.env.VITE_BUILDER_SITE ? new URL(import.meta.env.VITE_BUILDER_SITE) : null;
const host = window.location.hostname;
const onBuilderName = Boolean(builder) && (host === builder.hostname || host === 'www.' + builder.hostname);
const path = onPortfolioSite ? '/p' + window.location.pathname : window.location.pathname;
const route = publishedRoute(path, host, onBuilderName ? '' : import.meta.env.VITE_PORTFOLIO_DOMAIN);
const label = route ? route.label : null;
const current = label ? new URL(publicProjectUrl(label, route.project), window.location.href) : null;
if (current && current.origin !== window.location.origin) window.location.replace(current.href);
else if (label === null && builder && builder.origin !== window.location.origin) {
  const { pathname, search, hash } = window.location;
  window.location.replace(new URL(pathname + search + hash, builder).href);
} else createRoot(document.getElementById('root')).render(label !== null
  ? <PublicPortfolio key={label} label={label} project={route.project} /> : <App />);
