# Web dependency security baseline

The November 9, 2026 audit found 18 advisory records in development dependencies
and none in production dependencies. Upgrade Vite to 7.3.7 and Vitest to 4.1.12,
which brings patched mocker and worker-pool dependencies. Targeted overrides
keep minimatch, brace-expansion 1.x, and source-map-js in patched ranges.

The worker-pool advisories require additional prototype-pollution conditions;
the audit did not demonstrate an application exploit. Vite is a development
server, and these changes do not turn vite preview into a production server.

Verification on Node 25.1.0: pnpm audit reports zero advisory records across the
resulting 405dependencies, including development and optional packages.
make check passes 394 API and 85 web tests, lint, formatting, and type checks.
The production build passes; the existing warning about the 656 KB JavaScript
chunk remains. Regression suites still use the actual repository UI.

Install with the checked pnpm lockfile. Node 22+ is already required by the
application. This is a dependency exposure fix, not evidence that every possible
application vulnerability has been eliminated.

Sources: [Vitest 4 migration guide](https://v4.vitest.dev/guide/migration.html),
[minimatch advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249),
[Vite deployment guide](https://vite.dev/guide/static-deploy).
