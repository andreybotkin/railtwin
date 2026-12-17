# Contributing

Thank you for helping. By taking part you agree to the
[code of conduct](CODE_OF_CONDUCT.md). Report security issues privately
([SECURITY.md](SECURITY.md)), never in a public issue.

## Setup

```bash
make install    # uv workspace, frontend dependencies, pre-commit hooks
make check      # the CI gate
make check-all  # the CI gate, the PostGIS integration suites and the frontend build
```

Requirements: [uv](https://docs.astral.sh/uv/) ≥ 0.13 (it installs Python
3.15), Node.js 26 LTS, Docker for the local stack and integration tests.

## Workflow

1. Branch from `main`: `feat/…`, `fix/…`, `docs/…`, `chore/…`.
2. Keep each pull request to one concern; refactors go in separate commits
   from behaviour changes.
3. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
   `feat(gateway): send deltas per viewport`.
4. Run `make check-all` locally, then open a pull request. Pull requests
   run no CI: the local run is the gate. On merge, `main` runs CI once more
   and deploys only if it passes.

### Local first, CI second

GitHub Actions minutes are a budget, so CI runs only on `main`, as the
first step of a release (`make check` and the frontend checks, in one job).
Branches and pull requests run nothing; every check is your responsibility
before you open a pull request, the slower ones included:

| Check | Command | Why it is local |
|---|---|---|
| PostGIS integration suites, with their own coverage gates | `make integration` | a database service and the full data load cost several minutes per run |
| Frontend production build | `make frontend-build` | `release.yml` builds it anyway, inside the image |
| Image builds | `docker compose build` | images are built once, on `main`, and pushed to GHCR |

Pushes to `main` that change only documentation do not release. CodeQL runs
weekly and on demand.

## Standards

| Area | Rule | Enforced by |
|---|---|---|
| Python style | ruff lint and format (`ruff.toml`) | pre-commit, CI |
| Python types | `mypy --strict` for every package | CI |
| Architecture | layer contracts in `pyproject.toml` | import-linter, CI |
| Tests | coverage may not drop below each package's `fail_under`, nor the frontend's `coverageThreshold` | pytest-cov, Jest, CI |
| Integration | raildbsetup and simulation keep their higher gates when run against PostGIS | `make integration` (local) |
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
- Tests that need PostGIS are marked `@pytest.mark.integration` and skip
  without `DATABASE_URL`. `make integration` starts a throwaway PostGIS,
  migrates it, runs the full reference-data load and then both suites; set
  `DATABASE_URL` to use an existing database instead. The tests write only
  inside transactions that are rolled back.
- Frontend logic worth testing lives in pure modules under `src/lib/`
  (protocol, interpolation, timelines) with Jest tests in
  `src/lib/__tests__/`. Components are tested with Testing Library next to
  them (`__tests__/*.test.tsx`), rendered through `src/test/render.tsx`,
  which supplies the English messages.

## Review checklist

- [ ] The change is covered by a test that fails without it.
- [ ] Contracts, OpenAPI documents and generated types are in step.
- [ ] Migrations are reversible and compatible with the running release.
- [ ] New configuration is documented in the service README and has a safe
      default; secrets come from the environment only.
- [ ] User-visible behaviour is noted in `CHANGELOG.md` under *Unreleased*.
- [ ] Decisions with lasting consequences have an ADR in `docs/adr/`.
