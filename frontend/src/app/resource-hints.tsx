/**
 * Connection hints for the origins the map talks to first: React hoists
 * them into <head>, so the first requests skip the DNS, TCP and TLS round
 * trips. (A `head.tsx` file is not read by the App Router.)
 */

'use client';

import { preconnect, prefetchDNS } from 'react-dom';

import { API_BASE_URL } from '@/lib/endpoints';

export function ResourceHints() {
  preconnect(API_BASE_URL, { crossOrigin: 'anonymous' });
  preconnect('https://tiles.openfreemap.org', { crossOrigin: 'anonymous' });
  prefetchDNS('https://server.arcgisonline.com');
  return null;
}
