/**
 * Web Mercator in MapLibre's 0..1 world units, the same values as
 * `MercatorCoordinate.fromLngLat([lon, lat]).x / .y` without allocating an
 * object: the 3D trains layer converts every vehicle on every frame.
 */

const DEG = Math.PI / 180;

export function mercatorX(lon: number): number {
  return (180 + lon) / 360;
}

export function mercatorY(lat: number): number {
  return (180 - Math.log(Math.tan(Math.PI / 4 + (lat * DEG) / 2)) / DEG) / 360;
}
