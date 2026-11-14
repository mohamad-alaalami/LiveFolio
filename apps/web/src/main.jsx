import "@fontsource-variable/dm-sans";
import React from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './Landing';
import { PublicPortfolio, publishedLabel } from './PublicPortfolio';
import './style.css';

const label = publishedLabel(window.location.pathname, window.location.hostname, import.meta.env.VITE_PORTFOLIO_DOMAIN);
createRoot(document.getElementById('root')).render(label !== null ? <PublicPortfolio key={label} label={label} /> : <App />);
