# Documentation

| Start here | |
|---|---|
| [README](../README.md) | what RailTwin is, quick start |
| [ARCHITECTURE](../ARCHITECTURE.md) | containers, data flow, read model, deployment |
| [CONTRIBUTING](../CONTRIBUTING.md) | workflow, standards, changing contracts |

## Decisions

[Architecture Decision Records](adr/): why the system looks the way it does.

## Interfaces

| Interface | Specification |
|---|---|
| Public REST (gateway) | [api/gateway.openapi.json](api/gateway.openapi.json) |
| Internal REST (simulation-api) | [api/simulation.openapi.json](api/simulation.openapi.json) |
| Live stream `WS /ws/trajectory` | [api/asyncapi.yaml](api/asyncapi.yaml) |

The OpenAPI documents are generated (`make openapi`) and checked for drift in
CI; do not edit them by hand.

## Design notes

| Note | Topic |
|---|---|
| [physics-simulation.md](physics-simulation.md) | train dynamics, track profiles, speed limits, leg caching |
| [precomputed-movement-plan.md](precomputed-movement-plan.md) | movement plans precomputed by `raildbsetup` and their runtime replay |
| [data-collection.md](data-collection.md) | live delay collection and how the frontend consumes the stream |

## Operations

[Runbooks](runbooks/): first-time setup, deploy, rollback, backup restore,
troubleshooting.

## Services

[simulation](../simulation/README.md) ·
[gateway](../gateway/README.md) ·
[raildbsetup](../raildbsetup/README.md) ·
[raildatacollector](../raildatacollector/README.md) ·
[frontend](../frontend/README.md) ·
[railtwin-core](../packages/railtwin-core/README.md)
