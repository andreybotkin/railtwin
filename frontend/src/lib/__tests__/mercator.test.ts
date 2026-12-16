import { mercatorX, mercatorY } from '@/lib/mercator';

// Reference values from MapLibre's mercatorXfromLng / mercatorYfromLat
// (maplibre-gl itself needs WebGL, so it is not imported under jest).
describe('mercator', () => {
  it('maps the origin to the middle of the world', () => {
    expect(mercatorX(0)).toBe(0.5);
    expect(mercatorY(0)).toBeCloseTo(0.5, 12);
  });

  it('spans the world between the antimeridians and the Mercator limit', () => {
    expect(mercatorX(-180)).toBe(0);
    expect(mercatorX(180)).toBe(1);
    expect(mercatorY(85.0511287798)).toBeCloseTo(0, 9);
    expect(mercatorY(-85.0511287798)).toBeCloseTo(1, 9);
  });

  it('matches MapLibre for Bangkok', () => {
    // MercatorCoordinate.fromLngLat([100.5018, 13.7563])
    expect(mercatorX(100.5018)).toBeCloseTo(0.779171667, 9);
    expect(mercatorY(13.7563)).toBeCloseTo(0.4614155566, 9);
  });
});
