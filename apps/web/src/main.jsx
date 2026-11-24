import "@fontsource-variable/dm-sans";
import "@fontsource-variable/bricolage-grotesque/standard.css";
import React from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './Landing';
import { PublicPortfolio, publishedLabel } from './PublicPortfolio';
import './style.css';
import './design/tokens.css';
import './design/base.css';
import './design/components.css';
import './design/shell.css';
import './design/landing.css';
import './design/entry.css';
import './design/studio.css';
import './design/editors.css';
import './design/admin.css';

const label = publishedLabel(window.location.pathname, window.location.hostname, import.meta.env.VITE_PORTFOLIO_DOMAIN);
createRoot(document.getElementById('root')).render(label !== null ? <PublicPortfolio key={label} label={label} /> : <App />);
