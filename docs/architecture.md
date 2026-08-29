# Architecture

> Status: skeleton. Each section is filled in by the phase that builds it.

## Components

- **web** — React 18 + TypeScript, Vite, Tailwind, TanStack Query, Recharts.
  Renders exclusively from our API. Never talks to GitHub.
- **api** — Python 3.14, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async, psycopg 3).
  Owns the GitHub access token; the browser never sees it.
- **db** — PostgreSQL 16. The dashboard reads from here, never live from GitHub.
- **sync** — APScheduler jobs in the API process. Pulls from GitHub on a schedule
  and on demand, writes to the database.

## Request lifecycle

_Phase 1._

## Sync lifecycle

_Phase 2._

## Rate limit and cache strategy

_Phase 2._
