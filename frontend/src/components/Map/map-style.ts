/**
 * Base map styles (vector tiles from OpenFreeMap, imagery from Esri) and the
 * optional 3D building layer.
 *
 * OpenFreeMap serves OpenMapTiles vector tiles without an API key; every
 * style exposes the same `openmaptiles` source, so the 3D building layer can
 * be added on top of any theme.
 */

import type {
  FillExtrusionLayerSpecification,
  StyleSpecification,
} from 'maplibre-gl';

export type MapTheme = 'light' | 'dark' | 'satellite';

const OPENFREEMAP = 'https://tiles.openfreemap.org';
export const GLYPHS_URL = `${OPENFREEMAP}/fonts/{fontstack}/{range}.pbf`;
/** A font every OpenFreeMap glyph range (Thai included) is published for. */
export const LABEL_FONT = ['Noto Sans Regular'];
export const LABEL_FONT_BOLD = ['Noto Sans Bold'];

const SATELLITE_STYLE: StyleSpecification = {
  version: 8,
  glyphs: GLYPHS_URL,
  sources: {
    imagery: {
      type: 'raster',
      tiles: [
        'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      ],
      tileSize: 256,
      maxzoom: 19,
      attribution:
        'Imagery &copy; Esri, Maxar, Earthstar Geographics, and the GIS User Community',
    },
    // Building footprints for the 3D layer, also over imagery.
    openmaptiles: {
      type: 'vector',
      url: `${OPENFREEMAP}/planet`,
    },
  },
  layers: [{ id: 'imagery', type: 'raster', source: 'imagery' }],
};

export function baseStyle(theme: MapTheme): string | StyleSpecification {
  if (theme === 'satellite') return SATELLITE_STYLE;
  return `${OPENFREEMAP}/styles/${theme === 'dark' ? 'dark' : 'positron'}`;
}

export const BUILDINGS_LAYER_ID = 'rt-buildings-3d';

export function buildingsLayer(
  theme: MapTheme
): FillExtrusionLayerSpecification {
  return {
    id: BUILDINGS_LAYER_ID,
    type: 'fill-extrusion',
    source: 'openmaptiles',
    'source-layer': 'building',
    minzoom: 14,
    filter: ['!', ['has', 'hide_3d']],
    paint: {
      'fill-extrusion-color': theme === 'dark' ? '#3a4152' : '#dcdad5',
      'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
      'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 6],
      // Fade in so the switch from flat footprints is not abrupt.
      'fill-extrusion-opacity': [
        'interpolate',
        ['linear'],
        ['zoom'],
        14,
        0,
        15,
        0.85,
      ],
    },
  };
}
