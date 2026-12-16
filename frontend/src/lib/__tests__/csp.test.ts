import { buildCsp } from '../csp';

const directive = (csp: string, name: string): string[] =>
  csp
    .split('; ')
    .find((d) => d.startsWith(`${name} `))
    ?.split(' ')
    .slice(1) ?? [];

describe('buildCsp', () => {
  const prod = buildCsp({
    nonce: 'abc123',
    apiUrl: 'https://api.rthfi.com',
    wsUrl: 'wss://api.rthfi.com',
    dev: false,
  });

  it('runs only nonce-carrying scripts and what they load', () => {
    const scripts = directive(prod, 'script-src');
    expect(scripts).toContain("'nonce-abc123'");
    expect(scripts).toContain("'strict-dynamic'");
    expect(scripts).not.toContain("'unsafe-eval'");
  });

  it('lets the page reach the gateway, the map tiles and analytics', () => {
    const connect = directive(prod, 'connect-src');
    expect(connect).toEqual(
      expect.arrayContaining([
        'https://api.rthfi.com',
        'wss://api.rthfi.com',
        'https://tiles.openfreemap.org',
        'https://server.arcgisonline.com',
        'https://*.google-analytics.com',
      ])
    );
  });

  it('blocks plugins, base and framing by other sites, and upgrades http', () => {
    expect(directive(prod, 'object-src')).toEqual(["'none'"]);
    expect(directive(prod, 'base-uri')).toEqual(["'self'"]);
    expect(directive(prod, 'frame-ancestors')).toEqual(["'self'"]);
    expect(prod.split('; ')).toContain('upgrade-insecure-requests');
  });

  it('does not upgrade requests when the gateway is plain http', () => {
    const local = buildCsp({
      nonce: 'n',
      apiUrl: 'http://localhost:8002',
      wsUrl: 'ws://localhost:8002',
      dev: false,
    });
    expect(local).not.toContain('upgrade-insecure-requests');
    expect(directive(local, 'script-src')).not.toContain("'unsafe-eval'");
  });

  it('allows eval and local sockets only in development', () => {
    const dev = buildCsp({
      nonce: 'n',
      apiUrl: 'http://localhost:8002',
      wsUrl: 'ws://localhost:8002',
      dev: true,
    });
    expect(directive(dev, 'script-src')).toContain("'unsafe-eval'");
    expect(directive(dev, 'connect-src')).toContain('ws://localhost:8002');
    expect(dev).not.toContain('upgrade-insecure-requests');
  });

  it('drops a malformed gateway URL instead of breaking the policy', () => {
    const csp = buildCsp({ nonce: 'n', apiUrl: 'nope', wsUrl: '', dev: false });
    expect(directive(csp, 'connect-src')[0]).toBe("'self'");
    expect(csp).not.toContain('null');
  });
});
