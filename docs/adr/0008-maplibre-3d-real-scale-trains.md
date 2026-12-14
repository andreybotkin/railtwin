# 0008. Render the map with MapLibre GL and real-scale 3D trains

- Status: Accepted
- Date: 2026-12
- Supersedes: [0005](0005-leaflet-map-renderer.md)

## Context

0005 kept Leaflet and listed what it rules out: vector basemaps, 3D, GPU
animation. The product now needs exactly that. Trains are to be shown the
way Bangkok's skytrain trackers show them: on a pitched 3D map, every
locomotive and carriage at its real size, bending through curves, with the
next station and its ETA above the train.

Leaflet draws trains as screen-pixel DOM markers, so a carriage cannot have
a size in metres, and its camera cannot tilt. The simulation already sends
what real scale needs: the route polyline, the head position in metres
(`head_distance_m`) and the consist (locomotive and carriage lengths).

## Decision

- MapLibre GL renders the map: OpenFreeMap vector tiles (no API key) for the
  light and dark themes, Esri imagery for satellite, optional extruded OSM
  buildings, and a 3D (pitched, rotatable) or flat 2D view.
- three.js renders the trains in a MapLibre custom layer. Every body part is
  one `InstancedMesh`, so the fleet costs a handful of draw calls. Vehicles
  are placed in metres along the route (`route-line.ts`, `consist-layout.ts`);
  each sits on the rail like a carriage on two bogies, as the chord between
  its front and rear ends.
- Below zoom 12.5 a carriage is a few pixels wide, so trains are points.
- A route polyline is measured once per trajectory and queried by bisection;
  the animation loop never re-measures it (the same mistake cost the
  simulation worker its whole CPU limit).

## Consequences

- The map needs WebGL 2. Every browser this site targets has it; Leaflet's
  no-WebGL fallback is gone.
- The CARTO key and its build argument are gone; the basemap needs no secret.
- MapLibre 6 starts its tile worker from a separate file; `prebuild` copies
  it to `public/vendor/`.
- The trains layer repaints every frame only while a visible train moves.
- Track lines lie on the ground while carriage bodies stand 0.9–3.5 m
  above it, so in a pitched view a train looks shifted toward the horizon
  from the line it runs on. That is perspective, not a data error: the
  trajectory's `route_coords` coincide with the network edges.
