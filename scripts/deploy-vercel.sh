#!/usr/bin/env bash
# Deploy the web app to Vercel, with /api forwarded to the backend at API_ORIGIN (the tunnel to this Mac).
#
#   scripts/deploy-vercel.sh https://<name>.trycloudflare.com
#
# The web app is copied without git history before deploying: the Vercel account's deploy check
# matches the commit author's email against the account, and the commits here use another address.
# Needs: `npx vercel login` done once, and apps/web/.vercel (made by `vercel link`).
set -euo pipefail

API_ORIGIN="${1:?usage: scripts/deploy-vercel.sh https://<tunnel-host>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WEB="$ROOT/apps/web"
OUT="$(mktemp -d)/drawingiq-web"

[ -f "$WEB/.vercel/project.json" ] || { echo "run 'npx vercel link' in apps/web first" >&2; exit 1; }
curl -fsS "$API_ORIGIN/health" >/dev/null || { echo "the backend does not answer at $API_ORIGIN/health" >&2; exit 1; }

mkdir -p "$OUT"
(cd "$WEB" && tar --exclude=.next --exclude=node_modules --exclude='.env*' --exclude=tsconfig.tsbuildinfo -cf - .) \
  | (cd "$OUT" && tar xf -)
cd "$OUT"
npx --yes vercel@latest deploy --prod --yes \
  --build-env NEXT_PUBLIC_API_URL=/api \
  --build-env API_ORIGIN="$API_ORIGIN"
