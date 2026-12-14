# 0005. Render the map with Leaflet instead of MapLibre GL

- Status: Superseded by [0008](0008-maplibre-3d-real-scale-trains.md)
- Date: 2026-11

## Context

The frontend carried two map stacks: an earlier MapLibre GL / react-map-gl
implementation and the Leaflet implementation that the application actually
rendered. The MapLibre layers were no longer mounted anywhere but still
shipped in the dependency tree, the type definitions and the documentation.

The workload is about 600 stations, a track network of about 1,200 edges,
and at most 126 scheduled trains, of which a few dozen are moving at once.

## Decision

Keep Leaflet (react-leaflet, marker clustering for stations) as the only map
renderer and remove the MapLibre code and dependencies.

## Consequences

- One rendering model, simpler code, smaller bundle and dependency surface.
- Leaflet's DOM and SVG rendering is comfortably fast at this scale and
  works on low-end mobile devices without WebGL.
- Vector-tile basemaps, 3D terrain and GPU-driven animation of thousands of
  objects are out of reach. If the scale grows by an order of magnitude,
  revisit with MapLibre GL or deck.gl.
