# Releases and deploys (platform-neutral)

Scope ends at "a verified artifact runs at a URL and passed a smoke test". Platform pages show environment, approval and OIDC syntax.

## Shape
```
PR    ─► gates ─► preview deploy (optional, no production secrets)
main  ─► gates ─► build once ─► staging ─► smoke ─► production (approval or tag) ─► smoke ─► rollback on fail
tag   ─► release: same build, publish package/image with provenance, release notes
```

## Rules
1. **Build once.** The deploy job consumes the artifact or image digest produced by the build job of the same commit. No rebuild per environment; environment differences come from runtime config.
2. **Production is protected:** an environment with required approval, or a tag pattern only maintainers can push. Production credentials live there and nowhere else.
3. **One deploy at a time per environment** (concurrency group / resource group / lock); never cancel a running deploy.
4. **Migrations first, compatible both ways:** a separate step from the same commit, before the app rolls out. Expand (add columns/tables, write both) → deploy → contract in a later release. Never run reset/force-push migration commands against shared databases from CI.
5. **Smoke test the real URL** after every deploy (script below). `/healthz` should touch the database and critical dependencies.
6. **Rollback:** keep the last-good digest/release id. On smoke failure, redeploy it automatically or print the one rollback command in the job summary, then fail the job.
7. **Deploy credentials:** OIDC / workload identity where the target supports it; otherwise a token scoped to one app, on the protected environment.

## Smoke test (`scripts/smoke.sh`)
```bash
#!/usr/bin/env bash
set -euo pipefail
url="${1:?usage: smoke.sh <base-url>}"
for _ in $(seq 1 10); do
  if curl -fsS --max-time 5 "$url/healthz" >/dev/null; then echo "healthy: $url"; exit 0; fi
  sleep 6
done
echo "smoke failed: $url" >&2
exit 1
```

## Targets
| Target | Auth | Deploy | Rollback |
|---|---|---|---|
| Vercel | Git integration (preferred: CI only gates, Vercel deploys), or `VERCEL_TOKEN` scoped to the team | `vercel pull --yes --environment=production` → `vercel build --prod` → `vercel deploy --prebuilt --prod` | `vercel rollback` / promote previous |
| Cloudflare Workers/Pages | API token scoped to one account and the Workers/Pages permission | `wrangler deploy` / `wrangler pages deploy` | `wrangler rollback` |
| Netlify | `NETLIFY_AUTH_TOKEN` + site id | `netlify deploy --prod --dir <out>` | restore previous deploy in UI/API |
| Fly.io | `fly tokens create deploy -a <app>` (app-scoped) | `fly deploy --image <registry>/<img>@<digest>`; migrations via `release_command` | `fly releases` → `fly deploy --image <previous>` |
| Render / Railway | deploy hook URL or service token | trigger hook with image digest | redeploy previous in dashboard/API |
| AWS | OIDC role, trust policy limited to repo + branch/environment | ECS/Lambda/App Runner update with the digest | previous task definition / alias |
| GCP | Workload Identity Federation, provider limited to repo | `gcloud run deploy --image <digest>` | `gcloud run services update-traffic --to-revisions <prev>=100` |
| Azure | Workload identity federation service connection / federated credential | `az containerapp update --image <digest>` / webapp deploy | previous revision |
| VPS over SSH | deploy key on protected env; host key pinned in `known_hosts` (never `StrictHostKeyChecking=no`) | pull image by digest, `docker compose up -d` | re-run with previous digest |
| Supabase | `SUPABASE_ACCESS_TOKEN` + project ref on protected env | `supabase db push` (migration step) then app deploy | forward-fix migration; app rollback as above |

## Releases
- **Versioning:** release-please or changesets (PR-based: the release PR is reviewed and merged), or semantic-release. The release job runs on the tag or the merged release PR, not on every push.
- **Publish with provenance:** npm `publish --provenance` (needs OIDC), PyPI trusted publishing, crates.io trusted publishing, container images with build attestations (`actions/attest-build-provenance`, cosign keyless signing, GitLab SLSA provenance).
- **No cache in release jobs** (cache poisoning).
- Release notes from commits/PR titles; never let the pipeline push to the protected branch except the release bot through a scoped token.

## Preview environments
Worth it for web UIs. Prefer the platform's native previews (Vercel, Netlify, Cloudflare). Pipeline-built previews run from PR context without production secrets, so fork PRs skip them.

## Out of scope
Kubernetes manifests, Helm charts, ArgoCD/Flux, progressive delivery (Argo Rollouts, Flagger). The pipeline's job ends at "image pushed by digest and the GitOps repo/PR updated"; say this to the user and suggest a dedicated review of the cluster side.
