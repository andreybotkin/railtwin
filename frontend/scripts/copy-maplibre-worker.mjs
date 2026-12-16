// Copies MapLibre's web worker into public/ so the map can load it.
//
// MapLibre GL 6 starts its tile worker from a separate module file that it
// looks for next to its own bundle; Next.js only emits its own chunks there.
// The file is served from /vendor/ and selected with setWorkerUrl(), see
// src/components/Map/maplibre-worker.ts. Runs before `dev` and `build`.

import { copyFileSync, mkdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const pkgPath = require.resolve('maplibre-gl/package.json');
const { version } = JSON.parse(readFileSync(pkgPath, 'utf8'));

const target = join(root, 'public', 'vendor');
mkdirSync(target, { recursive: true });
copyFileSync(
  join(dirname(pkgPath), 'dist', 'maplibre-gl-worker.mjs'),
  join(target, 'maplibre-gl-worker.mjs')
);
console.log(`maplibre-gl ${version} worker copied to public/vendor/`);
