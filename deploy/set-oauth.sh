#!/usr/bin/env bash
# Store the GitHub OAuth App credentials in deploy/.env and restart the API.
# Run on the host: ./deploy/set-oauth.sh   (the secret is read without echo)
set -euo pipefail
cd "$(dirname "$0")"
read -rp "GitHub OAuth App Client ID: " id
read -rsp "GitHub OAuth App Client secret: " secret; echo
[[ -n "$id" && -n "$secret" ]] || { echo "Both values are required." >&2; exit 1; }
umask 077
grep -vE '^GITHUB_CLIENT_(ID|SECRET)=' .env > .env.new || true
printf 'GITHUB_CLIENT_ID=%s\nGITHUB_CLIENT_SECRET=%s\n' "$id" "$secret" >> .env.new
mv .env.new .env
sudo docker compose up -d api
echo "Saved. The API restarted with the new OAuth App."
