# Contributing

## Setup

```bash
make install    # uv workspace, frontend dependencies, pre-commit hooks
make check      # the CI gate, minus integration tests
```

Requirements: [uv](https://docs.astral.sh/uv/) ≥ 0.13 (it installs Python
3.14), Node.js 26 LTS, Docker for the local stack and integration tests.

## Workflow

1. Branch from `main`: `feat/…`, `fix/…`, `docs/…`, `chore/…`.
2. Keep each pull request to one concern; refactors go in separate commits
   from behaviour changes.
3. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
   `feat(gateway): send deltas per viewport`.
4. Open a pull request. CI must be green; `main` deploys on merge.

## Standards

| Area | Rule | Enforced by |
|---|---|---|
| Python style | ruff lint and format (`ruff.toml`) | pre-commit, CI |
| Python types | `mypy --strict` for every package | CI |
| Architecture | layer contracts in `pyproject.toml` | import-linter, CI |
| Tests | coverage may not drop below each package's `fail_under` | pytest-cov, CI |
| TypeScript | ESLint (zero warnings), Prettier, `tsc --noEmit` | pre-commit, CI |
| Secrets | none in the repository, ever | gitleaks (pre-commit, CI) |
| Language | code, comments, docs and commit messages in English | review |

## Changing a contract

Contracts between processes live in `packages/railtwin-core`
([ADR-0002](docs/adr/0002-shared-kernel.md)).

- **HTTP response models.** Change the Pydantic model, then run
  `make openapi` and commit the regenerated `docs/api/*.openapi.json` and
  `frontend/src/types/generated/` with the change. CI fails if they drift.
- **WebSocket messages.** Update `railtwin_core.contracts.realtime`,
  `docs/api/asyncapi.yaml` and `frontend/src/lib/trajectory-protocol.ts`
  together; the gateway tests validate every frame against the contract.
- **Redis keys.** Only through `railtwin_core.redis_keys`. Keep the old key
  for one release if a reader and a writer deploy separately.
- **Database schema.** Change `railtwin_core.db.models`, then:

  ```bash
  cd raildbsetup
  uv run alembic revision --autogenerate -m "describe the change"
  ```

  Review the generated migration. Keep it backward compatible with the
  previous release (expand first, contract one release later) so rollbacks
  stay safe.

## Tests

- Unit tests sit next to each package (`<package>/tests`) and must not need
  a network, a database or Redis; use the fakes in each `conftest.py`.
- Tests that need PostGIS are marked `@pytest.mark.integration` and run in
  the CI integration job (`make test-integration` locally, with
  `DATABASE_URL` and `REDIS_URL` set).
- Frontend logic worth testing lives in pure modules under `src/lib/`
  (protocol, interpolation, timelines) with Jest tests in
  `src/lib/__tests__/`.

## Review checklist

- [ ] The change is covered by a test that fails without it.
- [ ] Contracts, OpenAPI documents and generated types are in step.
- [ ] Migrations are reversible and compatible with the running release.
- [ ] New configuration is documented in the service README and has a safe
      default; secrets come from the environment only.
- [ ] User-visible behaviour is noted in `CHANGELOG.md` under *Unreleased*.
- [ ] Decisions with lasting consequences have an ADR in `docs/adr/`.
