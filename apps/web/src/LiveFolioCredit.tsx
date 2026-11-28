import React from 'react';
import { BrandMark } from './ui/Icon';

// Every template ends with this credit, styled to fit it (design/templates.css). It is
// part of the template, not content, so owners cannot edit or remove it. Main portfolio
// pages only: a live-demo page leaves its space to the demo.

// The one switch for the credit, should a plan without it ever exist. Always on today.
export function showLiveFolioCredit() {
  return true;
}

// LiveFolio's own site, tagged so sign-ups from portfolios can be counted. The tag says
// only that the visitor came from a portfolio, not from which one.
export function liveFolioCreditUrl() {
  const url = new URL(import.meta.env.VITE_BUILDER_SITE || 'https://livefolio.site/');
  url.searchParams.set('ref', 'portfolio');
  return url.href;
}

export function LiveFolioCredit() {
  if (!showLiveFolioCredit()) return null;
  return <footer className="lf-credit">
    <a href={liveFolioCreditUrl()}><BrandMark size={18} /><span>Made with LiveFolio</span></a>
  </footer>;
}
