/**
 * Adds a per-request Content-Security-Policy with a fresh nonce to every
 * page. Next.js reads the nonce from the request's CSP header and puts it
 * on its own scripts; the pages are rendered per request anyway (the locale
 * comes from a cookie), so the nonce costs no static optimisation.
 */

import { NextResponse, type NextRequest } from 'next/server';

import { buildCsp } from '@/lib/csp';
import { API_BASE_URL, WS_BASE_URL } from '@/lib/endpoints';

export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const csp = buildCsp({
    nonce,
    apiUrl: API_BASE_URL,
    wsUrl: WS_BASE_URL,
    dev: process.env.NODE_ENV === 'development',
  });

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set('x-nonce', nonce);
  requestHeaders.set('Content-Security-Policy', csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set('Content-Security-Policy', csp);
  return response;
}

export const config = {
  matcher: [
    {
      // Pages only: not build assets, the MapLibre worker, the health
      // endpoint or static files.
      source:
        '/((?!_next/static|_next/image|vendor/|healthz|favicon.ico|icon.svg|robots.txt|sitemap.xml|manifest.webmanifest).*)',
      missing: [
        { type: 'header', key: 'next-router-prefetch' },
        { type: 'header', key: 'purpose', value: 'prefetch' },
      ],
    },
  ],
};
