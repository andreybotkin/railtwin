# Security policy

## Supported versions

Only the latest release on `main`, the one running at
[rthfi.com](https://rthfi.com), receives security fixes.

## Reporting a vulnerability

Please do not open a public issue. Report it privately through
[GitHub private vulnerability reporting](https://github.com/andreybotkin/railtwin/security/advisories/new)
with:

- the affected component (frontend, gateway, simulation, raildbsetup,
  raildatacollector, Kubernetes manifests or the CI pipeline);
- steps to reproduce, or a proof of concept;
- the impact as you understand it.

You can expect an acknowledgement within 5 working days and a status update
within 14 days. Once a fix is released, the advisory is published with
credit to the reporter, unless you prefer to stay anonymous.

## Scope

The public API is read-only and serves public timetable data, so the most
relevant reports concern:

- injection, SSRF or path traversal in the gateway or its reference proxy;
- bypasses of the rate limit or the WebSocket connection cap;
- Content-Security-Policy bypasses or XSS on the frontend;
- secrets or credentials exposed in the repository, images or CI logs;
- weaknesses in the Kubernetes manifests, such as privilege or network policy.

Denial-of-service through sheer traffic volume and findings that need a
compromised cluster are out of scope.

## How the project protects itself

gitleaks scans every pull request for secrets, CodeQL analyses the code on
`main` and weekly, Trivy blocks images with fixable critical vulnerabilities,
and Dependabot keeps dependencies current. Images are built only in GitHub
Actions and published to GHCR.
