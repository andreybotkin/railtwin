/**
 * Real-scale 3D trains: a MapLibre custom layer rendered with three.js.
 *
 * Every vehicle (locomotive or carriage) is drawn at its real size from the
 * consist the server sends, placed along the rail by `layoutConsist`. Each
 * body part is one `InstancedMesh`, so the whole fleet costs a handful of
 * draw calls whatever the number of trains.
 *
 * Precision: the scene origin follows the map centre every frame and vehicle
 * positions are expressed in metres from it. Placing them directly in
 * Mercator units (0..1 for the whole world) would lose centimetres to float32
 * rounding and make carriages jitter at street zoom.
 */

import {
  MercatorCoordinate,
  type CustomLayerInterface,
  type CustomRenderMethodInput,
  type Map as MapLibreMap,
} from 'maplibre-gl';
import * as THREE from 'three';

import type { Trajectory } from '@/types';
import {
  vehicleColors,
  layoutConsist,
  type VehiclePose,
} from '@/lib/consist-layout';
import { routeLineFor, windowDistanceAt, type LonLat } from '@/lib/route-line';
import { mercatorX, mercatorY } from '@/lib/mercator';
import { getTrajectoryFrameAt } from '@/lib/trajectory-interpolation';

/** Below this zoom a carriage is a few pixels; trains are drawn as points. */
export const TRAINS_3D_MIN_ZOOM = 12.5;

const LAYER_ID = 'rt-trains-3d';
const DEG = Math.PI / 180;

/** SRT metre-gauge rolling stock, metres. */
const BODY_WIDTH_M = 2.8;

interface PartSpec {
  name: string;
  /** Width and height in metres; length is the vehicle length minus `inset`. */
  width: number;
  height: number;
  /** Height of the part's underside above the rail. */
  base: number;
  inset: number;
  vehicles: 'all' | 'car' | 'locomotive' | 'lead' | 'aircon';
  /** `body` and `roof` are tinted per train; anything else is fixed. */
  color: 'body' | 'roof' | THREE.ColorRepresentation;
  emissive?: THREE.ColorRepresentation;
}

const PARTS: PartSpec[] = [
  {
    name: 'bogies',
    width: 2.1,
    height: 0.75,
    base: 0.15,
    inset: 3,
    vehicles: 'all',
    color: '#2a2c31',
  },
  {
    name: 'body',
    width: BODY_WIDTH_M,
    height: 2.55,
    base: 0.9,
    inset: 0.4,
    vehicles: 'all',
    color: 'body',
  },
  {
    name: 'windows',
    width: BODY_WIDTH_M + 0.04,
    height: 0.75,
    base: 2.05,
    inset: 2.4,
    vehicles: 'car',
    color: '#1d2b3a',
  },
  {
    name: 'cab',
    width: BODY_WIDTH_M + 0.04,
    height: 0.8,
    base: 2.1,
    inset: 0,
    vehicles: 'lead',
    color: '#1d2b3a',
  },
  {
    name: 'roof',
    width: BODY_WIDTH_M - 0.3,
    height: 0.35,
    base: 3.45,
    inset: 0.8,
    vehicles: 'all',
    // A light tint of the livery: from above the roof is what identifies a
    // train, and plain grey reads as a platform.
    color: 'roof',
  },
  {
    name: 'acPod',
    width: 1.5,
    height: 0.22,
    base: 3.8,
    inset: 8.0,
    vehicles: 'aircon',
    color: '#dde2e8',
  },
  {
    name: 'headlight',
    width: 0.9,
    height: 0.35,
    base: 1.3,
    inset: 0,
    vehicles: 'lead',
    color: '#fff6d5',
    emissive: '#fff1b0',
  },
];

interface TrainColors {
  car: THREE.Color;
  locomotive: THREE.Color;
  roof: THREE.Color;
}

export interface TrainsLayerOptions {
  colorFor: (trajectory: Trajectory) => string;
}

export class TrainsLayer3D implements CustomLayerInterface {
  readonly id = LAYER_ID;
  readonly type = 'custom' as const;
  readonly renderingMode = '3d' as const;

  private map: MapLibreMap | null = null;
  private renderer: THREE.WebGLRenderer | null = null;
  private readonly scene = new THREE.Scene();
  private readonly camera = new THREE.Camera();
  private meshes: THREE.InstancedMesh[] = [];
  private capacity = 0;

  private trajectories: Trajectory[] = [];
  private selectedId: number | null = null;
  /** Vehicle poses of the last rendered frame, for picking and labels. */
  readonly poses = new Map<number, VehiclePose[]>();

  // Scratch objects reused every frame.
  private readonly matrix = new THREE.Matrix4();
  private readonly vehicleMatrix = new THREE.Matrix4();
  private readonly partMatrix = new THREE.Matrix4();
  private readonly position = new THREE.Vector3();
  private readonly quaternion = new THREE.Quaternion();
  private readonly scale = new THREE.Vector3();
  private readonly zAxis = new THREE.Vector3(0, 0, 1);
  private readonly projection = new THREE.Matrix4();
  private readonly local = new THREE.Matrix4();
  private readonly localScale = new THREE.Vector3();
  private readonly counts = new Array<number>(PARTS.length).fill(0);
  private readonly palette = new Map<string, TrainColors>();

  constructor(private readonly options: TrainsLayerOptions) {
    this.scene.add(new THREE.HemisphereLight('#ffffff', '#8a8f98', 1.6));
    const sun = new THREE.DirectionalLight('#ffffff', 1.4);
    sun.position.set(-0.6, -0.8, 1.4); // from the south-west, high
    this.scene.add(sun);
  }

  setTrajectories(trajectories: Trajectory[]): void {
    this.trajectories = trajectories;
    this.map?.triggerRepaint();
  }

  setSelected(trainId: number | null): void {
    this.selectedId = trainId;
    this.map?.triggerRepaint();
  }

  onAdd(map: MapLibreMap, gl: WebGL2RenderingContext): void {
    this.map = map;
    this.renderer = new THREE.WebGLRenderer({
      canvas: map.getCanvas(),
      context: gl,
      antialias: true,
    });
    this.renderer.autoClear = false;
    this.ensureCapacity(512);
  }

  onRemove(): void {
    if (this.idleTimer !== null) clearTimeout(this.idleTimer);
    this.idleTimer = null;
    for (const mesh of this.meshes) {
      mesh.geometry.dispose();
      (mesh.material as THREE.Material).dispose();
      this.scene.remove(mesh);
    }
    this.meshes = [];
    this.capacity = 0;
    this.renderer?.dispose();
    this.renderer = null;
    this.map = null;
    this.poses.clear();
  }

  render(_gl: WebGL2RenderingContext, args: CustomRenderMethodInput): void {
    const map = this.map;
    const renderer = this.renderer;
    if (!map || !renderer) return;
    this.poses.clear();
    if (map.getZoom() < TRAINS_3D_MIN_ZOOM || this.trajectories.length === 0) {
      return;
    }

    const now = Date.now();
    const bounds = map.getBounds().toArray();
    const center = map.getCenter();
    const origin = MercatorCoordinate.fromLngLat(center, 0);
    const metre = origin.meterInMercatorCoordinateUnits();

    // Generous margin so trains entering the view are already placed.
    const pad = 0.02;
    const [minLon, minLat] = [bounds[0][0] - pad, bounds[0][1] - pad];
    const [maxLon, maxLat] = [bounds[1][0] + pad, bounds[1][1] + pad];

    const vehicles: {
      pose: VehiclePose;
      colors: TrainColors;
      selected: boolean;
      isLead: boolean;
      hasAircon: boolean;
    }[] = [];
    let anyMoving = false;
    for (const trajectory of this.trajectories) {
      if (trajectory.route_coords.length < 2) continue;
      const frame = getTrajectoryFrameAt(now, trajectory);
      if (!frame) continue;
      if (
        frame.lon < minLon ||
        frame.lon > maxLon ||
        frame.lat < minLat ||
        frame.lat > maxLat
      ) {
        continue;
      }
      const line = routeLineFor(trajectory.route_coords as unknown as LonLat[]);
      const poses = layoutConsist({
        line,
        consist: trajectory.consist,
        headDistanceM: windowDistanceAt(
          line,
          trajectory.route_window,
          frame.geomFraction
        ),
        travelForward: frame.travelForward,
      });
      this.poses.set(trajectory.train_id, poses);
      if (frame.fresh && frame.speedKmh > 0) anyMoving = true;
      const selected = trajectory.train_id === this.selectedId;
      const colors = this.colorsFor(
        this.options.colorFor(trajectory),
        selected
      );
      for (let poseIdx = 0; poseIdx < poses.length; poseIdx++) {
        const pose = poses[poseIdx];
        const v = pose.vehicle;
        let hex: string | null = null;
        if (v) {
          if (v.travel_class === '1') hex = '#be123c';
          else if (v.aircon === false && v.kind === 'seat') hex = '#b45309';
          else hex = vehicleColors[v.kind];
        }
        const tint = hex ? this.colorsFor(hex, selected) : colors;
        const isLead = pose.kind === 'locomotive' || poseIdx === 0;
        const hasAircon =
          pose.kind === 'car' &&
          (v?.aircon === true || v?.kind === 'dining' || v?.kind === 'power');
        vehicles.push({ pose, colors: tint, selected, isLead, hasAircon });
      }
    }

    // The loops below run for every vehicle on every frame: they reuse
    // scratch objects instead of allocating (no per-vehicle closures,
    // MercatorCoordinate instances or matrices).
    this.ensureCapacity(vehicles.length);
    const counts = this.counts.fill(0);
    for (const { pose, colors, isLead, hasAircon } of vehicles) {
      // Metres east / north of the origin.
      this.position.set(
        (mercatorX(pose.lon) - origin.x) / metre,
        -(mercatorY(pose.lat) - origin.y) / metre,
        0
      );
      this.quaternion.setFromAxisAngle(this.zAxis, -pose.bearing * DEG);
      this.vehicleMatrix.compose(
        this.position,
        this.quaternion,
        this.scale.set(1, 1, 1)
      );

      for (let index = 0; index < PARTS.length; index++) {
        const part = PARTS[index];
        if (part.vehicles === 'lead') {
          if (!isLead) continue;
        } else if (part.vehicles === 'aircon') {
          if (!hasAircon) continue;
        } else if (part.vehicles !== 'all' && part.vehicles !== pose.kind) {
          continue;
        }
        const mesh = this.meshes[index];
        const length = Math.max(1, pose.lengthM - part.inset);
        if (part.name === 'cab' || part.name === 'headlight') {
          // Short pieces at the leading end of the locomotive.
          const depth = part.name === 'cab' ? 2.2 : 0.2;
          const y =
            pose.lengthM / 2 -
            depth / 2 +
            (part.name === 'headlight' ? 0.05 : -0.3);
          this.partMatrix
            .makeScale(part.width, depth, part.height)
            .setPosition(0, y, part.base);
        } else {
          this.partMatrix
            .makeScale(part.width, length, part.height)
            .setPosition(0, 0, part.base);
        }
        this.matrix.multiplyMatrices(this.vehicleMatrix, this.partMatrix);
        const i = counts[index]++;
        mesh.setMatrixAt(i, this.matrix);
        if (part.color === 'roof') {
          mesh.setColorAt(i, colors.roof);
        } else if (part.color === 'body') {
          mesh.setColorAt(
            i,
            pose.kind === 'locomotive' ? colors.locomotive : colors.car
          );
        }
      }
    }

    for (let index = 0; index < this.meshes.length; index++) {
      const mesh = this.meshes[index];
      mesh.count = counts[index];
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    }

    // Mercator 0..1 world → clip space (MapLibre's documented matrix for
    // simple mercator-only custom layers).
    this.projection.fromArray(
      args.defaultProjectionData.mainMatrix as unknown as number[]
    );
    this.local
      .makeTranslation(origin.x, origin.y, origin.z)
      .scale(this.localScale.set(metre, -metre, metre));
    this.camera.projectionMatrix.multiplyMatrices(this.projection, this.local);

    renderer.resetState();
    renderer.render(this.scene, this.camera);
    // Moving trains need every frame. Standing ones only need a check now
    // and then for departures: repainting the whole map at 60 fps for parked
    // trains would drain phone batteries.
    if (anyMoving) map.triggerRepaint();
    else if (vehicles.length > 0) this.scheduleIdleRepaint();
  }

  private idleTimer: ReturnType<typeof setTimeout> | null = null;

  private scheduleIdleRepaint(): void {
    if (this.idleTimer !== null) return;
    this.idleTimer = setTimeout(() => {
      this.idleTimer = null;
      this.map?.triggerRepaint();
    }, 1000);
  }

  /** Body colours of a train, built once per colour rather than per frame. */
  private colorsFor(base: string, selected: boolean): TrainColors {
    const key = `${base}|${selected}`;
    let colors = this.palette.get(key);
    if (!colors) {
      const car = new THREE.Color(base);
      if (selected) car.offsetHSL(0, 0.05, 0.12);
      const locomotive = car.clone().offsetHSL(0, 0, -0.12);
      const roof = car.clone().lerp(new THREE.Color('#ffffff'), 0.45);
      colors = { car, locomotive, roof };
      this.palette.set(key, colors);
    }
    return colors;
  }

  private ensureCapacity(vehicles: number): void {
    if (vehicles <= this.capacity) return;
    const capacity = Math.max(vehicles, this.capacity * 2, 512);
    for (const mesh of this.meshes) {
      this.scene.remove(mesh);
      mesh.geometry.dispose();
      (mesh.material as THREE.Material).dispose();
    }
    this.meshes = PARTS.map((part) => {
      // Unit box with its base on z = 0, scaled per instance.
      const geometry = new THREE.BoxGeometry(1, 1, 1).translate(0, 0, 0.5);
      const material = new THREE.MeshLambertMaterial({
        color: tinted(part)
          ? '#ffffff'
          : (part.color as THREE.ColorRepresentation),
        emissive: part.emissive ?? '#000000',
      });
      const mesh = new THREE.InstancedMesh(geometry, material, capacity);
      mesh.frustumCulled = false;
      mesh.count = 0;
      if (tinted(part)) mesh.setColorAt(0, new THREE.Color('#ffffff'));
      this.scene.add(mesh);
      return mesh;
    });
    this.capacity = capacity;
  }
}

function tinted(part: PartSpec): boolean {
  return part.color === 'body' || part.color === 'roof';
}
