## What and why

<!-- One concern per pull request. Link the issue it closes, if any. -->

## How it was checked

- [ ] `make check-all` passes locally: the CI gate, the PostGIS integration
      suites and the frontend production build
- [ ] The change is covered by a test that fails without it

## Checklist

- [ ] Contracts, OpenAPI documents and generated types are in step (`make openapi`)
- [ ] Migrations are reversible and compatible with the running release
- [ ] New configuration is documented and has a safe default; no secrets in the diff
- [ ] User-visible behaviour is noted in `CHANGELOG.md` under *Unreleased*
- [ ] Decisions with lasting consequences have an ADR in `docs/adr/`
- [ ] Code, comments and documentation are in English
