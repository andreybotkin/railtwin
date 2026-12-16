/**
 * @jest-environment node
 */

import { GET } from '../route';

describe('GET /healthz', () => {
  it('answers ok and is never cached', async () => {
    const response = GET();

    expect(response.status).toBe(200);
    expect(response.headers.get('cache-control')).toBe('no-store');
    await expect(response.json()).resolves.toEqual({ status: 'ok' });
  });
});
