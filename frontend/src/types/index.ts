/**
 * Types of everything the UI receives over the network.
 *
 * They are generated from the services' OpenAPI documents
 * (`docs/api/*.openapi.json`, exported by `scripts/export_openapi.py`; run
 * `npm run generate:types` after a backend change). A contract change
 * therefore fails the type check instead of breaking at runtime. This module
 * only gives the generated schemas the short names the UI uses.
 */

import type { components as GatewayComponents } from './generated/gateway-api';
import type { components as SimulationComponents } from './generated/simulation-api';

type GatewaySchemas = GatewayComponents['schemas'];
type SimulationSchemas = SimulationComponents['schemas'];

// Reference data (simulation API, proxied by the gateway).
export type Schedule = SimulationSchemas['ScheduleResponse'];
export type StationSchedule = SimulationSchemas['StationScheduleResponse'];
export type TimetableSummary = SimulationSchemas['TimetableSummary'];
export type TimetableCatalog = SimulationSchemas['TimetableCatalogResponse'];
export type TimetableDetail = SimulationSchemas['TimetableDetailResponse'];
export type TimetableStop = SimulationSchemas['TimetableStop'];

// Live data (gateway).
export type Trajectory = GatewaySchemas['Trajectory'];
export type TrajectoryFrame = GatewaySchemas['TrajectoryFrame'];
export type TrajectoryStatus = TrajectoryFrame['status'];
export type Formation = GatewaySchemas['Formation'];
export type Vehicle = GatewaySchemas['Vehicle'];
export type ConsistSpec = GatewaySchemas['ConsistSpec'];
export type StopSequenceItem = GatewaySchemas['StopSequenceItem'];
export type TrainRoute = GatewaySchemas['TrainRoute'];
export type TrainStopSequence = StopSequenceItem[];

// Map topology (gateway).
export type MapSnapshot = GatewaySchemas['MapSnapshot'];
/** The UI's stations all come from the topology snapshot. */
export type Station = GatewaySchemas['MapStation'];
export type NetworkEdgeCollection = MapSnapshot['network_edges'];
