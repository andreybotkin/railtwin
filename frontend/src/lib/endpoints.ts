/**
 * Where the gateway is. NEXT_PUBLIC_* values are compiled into the bundle at
 * build time; the defaults are the local docker-compose gateway.
 */

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8002';

export const WS_BASE_URL =
  process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8002';
