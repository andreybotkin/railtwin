/**
 * Points MapLibre at its tile worker, copied to /vendor/ by
 * scripts/copy-maplibre-worker.mjs. Import before creating a map.
 */

import { getVersion, setWorkerUrl } from 'maplibre-gl';

// The version query busts browser caches when the package is upgraded.
setWorkerUrl(`/vendor/maplibre-gl-worker.mjs?v=${getVersion()}`);
