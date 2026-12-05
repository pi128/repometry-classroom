# Hosting RepoMetry Classroom

The hosted instance is one Docker Compose stack: Postgres, the API (one worker,
because the hourly sync runs inside it), nginx serving the dashboard with the API
under `/api`, and a Cloudflare tunnel. No port is opened on the host.

## One-time setup

1. **GitHub OAuth App** at <https://github.com/settings/developers> → *New OAuth App*:
   - Homepage URL: `https://<PUBLIC_HOST>`
   - Authorization callback URL: `https://<PUBLIC_HOST>/api/auth/callback`
2. **Cloudflare tunnel** with a public hostname `<PUBLIC_HOST>` → `http://web:80`.
   Copy its token.
3. `deploy/.env` (mode 600, never committed):

   ```
   PUBLIC_HOST=repometry.example.org
   POSTGRES_PASSWORD=...         # any long random string
   GITHUB_CLIENT_ID=...
   GITHUB_CLIENT_SECRET=...
   TOKEN_ENCRYPTION_KEY=...      # Fernet key, see the main README
   TUNNEL_TOKEN=...
   ```

## Run and update

```bash
cd deploy
docker compose up -d --build     # migrations run when the API starts
docker compose logs -f api
```

To update: `git pull` and run the same `up -d --build`. Data lives in
`deploy/data/postgres`; back it up with
`docker compose exec db pg_dump -U repometry repometry > backup.sql`.
