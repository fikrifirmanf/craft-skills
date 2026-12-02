# Bitbucket Pipelines

> Light page: checked against documentation and this skill's audit only, not against a live workspace. Verify settings named here in your workspace before relying on them.

File: `bitbucket-pipelines.yml`. Linter: this skill's audit; Bitbucket's online validator. Updates: Renovate (`bitbucket-pipelines` manager pins pipes and images).

| Principle | Bitbucket |
|---|---|
| Reusable steps | `pipe: atlassian/<name>:<exact version>`; never `:latest` or a major-only tag. Pipes are images: digest-pin them in deploy steps (`pipe: docker://<image>@sha256:...`). |
| Short-lived cloud auth | `oidc: true` on the step, then `$BITBUCKET_STEP_OIDC_TOKEN`; restrict the cloud trust on the repository UUID and deployment environment. |
| Secrets | Secured variables; production ones as **deployment variables** on the `production` deployment, with deployment permissions limited to the main branch and admins. |
| Timeouts | `options: max-time: 15` globally and `max-time:` per step. |
| One deploy at a time | `deployment: production` serialises by environment; add `concurrency-group` where available. |
| Hidden failures | No allow-failure keyword; watch for `\|\| true`, `set +e`, and work moved into `after-script` (it cannot fail the step). |
| Fork PRs | Secured and deployment variables are not passed to pipelines from forks; keep it that way. |
| Runners | `runs-on: [self.hosted, linux]` only for private repositories. |

## Skeleton
```yaml
image: node:22.12-slim
options:
  max-time: 20
definitions:
  caches:
    pnpm: $BITBUCKET_CLONE_DIR/.pnpm-store
  steps:
    - step: &check
        name: check
        caches: [pnpm]
        script:
          - corepack enable && pnpm config set store-dir .pnpm-store
          - pnpm install --frozen-lockfile
          - pnpm lint && pnpm exec tsc --noEmit && pnpm test && pnpm build
pipelines:
  pull-requests:
    '**':
      - step: *check
  branches:
    main:
      - step: *check
      - step:
          name: deploy
          deployment: production
          trigger: manual
          oidc: true
          script:
            - ./scripts/deploy.sh
            - ./scripts/smoke.sh https://example.com
```
Required checks: Repository settings → Branch restrictions → "Merge checks: minimum successful builds" (Premium enforces it).
