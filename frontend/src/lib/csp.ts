/**
 * The Content-Security-Policy of the pages, built per request with a fresh
 * nonce (see `src/proxy.ts`).
 *
 * Scripts: only those carrying the nonce (Next.js adds it to its own) and
 * what they load ('strict-dynamic'), so an injected <script> does not run.
 * `https:` and 'unsafe-inline' are ignored by browsers that understand
 * nonces and only keep very old ones working.
 *
 * Styles allow 'unsafe-inline': React renders `style` attributes, and a
 * nonce in style-src would make browsers ignore 'unsafe-inline'.
 */

export interface CspOptions {
  nonce: string;
  /** Gateway REST base URL, e.g. https://api.rthfi.com. */
  apiUrl: string;
  /** Gateway WebSocket base URL, e.g. wss://api.rthfi.com. */
  wsUrl: string;
  /** Development server: React needs eval there. */
  dev: boolean;
}

/** Base map vector tiles, glyphs and sprites; satellite imagery. */
const MAP_ORIGINS = [
  'https://tiles.openfreemap.org',
  'https://server.arcgisonline.com',
];

/** Google Analytics, loaded only after cookie consent. */
const ANALYTICS_ORIGINS = [
  'https://www.googletagmanager.com',
  'https://*.google-analytics.com',
  'https://*.analytics.google.com',
];

/** scheme://host[:port] of a URL; invalid URLs are dropped. */
function origin(url: string): string | null {
  try {
    const u = new URL(url);
    return `${u.protocol}//${u.host}`;
  } catch {
    return null;
  }
}

export function buildCsp({ nonce, apiUrl, wsUrl, dev }: CspOptions): string {
  const gateway = [origin(apiUrl), origin(wsUrl)].filter(
    (o): o is string => o !== null
  );
  const directives: Record<string, string[]> = {
    'default-src': ["'self'"],
    'script-src': [
      "'self'",
      `'nonce-${nonce}'`,
      "'strict-dynamic'",
      'https:',
      "'unsafe-inline'",
      ...(dev ? ["'unsafe-eval'"] : []),
    ],
    'style-src': ["'self'", "'unsafe-inline'"],
    'img-src': [
      "'self'",
      'data:',
      'blob:',
      ...MAP_ORIGINS,
      ...ANALYTICS_ORIGINS,
    ],
    'font-src': ["'self'", 'data:'],
    'connect-src': [
      "'self'",
      ...gateway,
      ...MAP_ORIGINS,
      ...ANALYTICS_ORIGINS,
      ...(dev ? ['ws:'] : []),
    ],
    'worker-src': ["'self'", 'blob:'],
    'manifest-src': ["'self'"],
    'object-src': ["'none'"],
    'base-uri': ["'self'"],
    'form-action': ["'self'"],
    'frame-ancestors': ["'self'"],
  };
  const policy = Object.entries(directives).map(
    ([name, values]) => `${name} ${[...new Set(values)].join(' ')}`
  );
  // Only for an HTTPS deployment: a local build talks to an http gateway.
  if (apiUrl.startsWith('https:')) policy.push('upgrade-insecure-requests');
  return policy.join('; ');
}
