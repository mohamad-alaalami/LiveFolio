# Preview compatibility reconciliation — 2026-11-15

Candidate checkout: C:/Users/User/AppData/Local/Temp/livefolio-compatibility-20261115.
Local branch: codex/preview-compatibility-20261115 (uncommitted candidate).
Original HJ checkout and its uncommitted preview work remain preserved. No commit,
push, PR update, platform API change or AWS deployment was performed.

The candidate combines committed HJ 433603b, main d779f10, and the full local
preview implementation. The package.json conflict is resolved by retaining
main's test:e2e command and Playwright dependency, adding the runtime-contract
workspace, and running build/test across both workspaces.

The lockfile was regenerated with neither node_modules nor an existing lockfile
present. Linux Rolldown/esbuild platform entries are now included. Comparing all
previously locked package paths found zero version changes for retained entries.
No dependency overrides or forced security upgrades were introduced.

All 64 tracked files under apps/api, apps/web and tests/e2e match origin/main.
The preview additions to Makefile and the existing workflow remain additive;
no platform authentication, database schema, frontend flow or backend endpoint
was changed. Shared secret/version/retirement integration remains with its owners.

Verified so far: 45 backend tests against disposable local PostgreSQL, 62 preview
tests including Docker isolation, 32 Windows JavaScript tests, both Windows
production builds, and official Terraform fmt/validate. PostgreSQL test containers
were removed. Linux Node 22.23.5 clean npm ci, all 32 JavaScript tests, and both
production builds also passed. Fresh preview and backend Docker builds and /health
smoke checks passed with status=ok; both smoke containers were removed.
GitHub-hosted checks have not been rerun because this
candidate has not been published. Browser E2E was preserved but not rerun.

The original GitHub readiness findings remain integration tasks for the platform
owners. This reconciliation does not claim that secrets, published-version
binding or retirement calls are implemented in the main backend.
