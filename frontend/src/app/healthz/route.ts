/**
 * Liveness and readiness endpoint for the container and Kubernetes probes.
 * It renders nothing and calls nothing, so a probe measures the Node server
 * itself, not the cost of rendering the map page.
 */

export const dynamic = 'force-dynamic';

export function GET(): Response {
  return Response.json(
    { status: 'ok' },
    { headers: { 'Cache-Control': 'no-store' } }
  );
}
