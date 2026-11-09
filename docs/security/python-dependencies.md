# Python dependency security baseline

The November 9, 2026 audit matched 33 GitHub advisory records across certifi,
Mako, filelock, and virtualenv in the previous lockfile. These are dependency
exposures, not evidence of a successful attack on RepoMetry.

- certifi is used by outbound HTTPS; upgrade 2026.7.22 to 2026.10.23.
- Mako is an Alembic dependency; upgrade 1.4.1 to 1.4.3. Its vulnerable
  Windows template-lookup path is not exposed as an application endpoint.
- filelock and virtualenv are developer-tool dependencies; upgrade 3.32.4
  to 4.2.10 and 21.7.7 to 21.15.6 respectively. virtualenv also needs the
  python-discovery update from 1.6.0 to 1.9.5.

`api/pyproject.toml` records transitive security floors so a regenerated lock
retains the patched ranges. `uv sync --all-groups --frozen --no-build` installs
the checked lockfile into an isolated environment.

Validation: all 61 registry package versions were queried against OSV after
the update, with zero matches. `make check` passes: 394 API tests and 85 web
tests, plus lint, formatting, and type checks. This does not prove the absence
of unknown vulnerabilities or audit packages outside this lockfile.

Sources: [OSV query API](https://google.github.io/osv.dev/api/#query-vulnerabilities-for-multiple-packages),
[certifi advisory](https://github.com/advisories/GHSA-6q48-6c7w-9gw2).
