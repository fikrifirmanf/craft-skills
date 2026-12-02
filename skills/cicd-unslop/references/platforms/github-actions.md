# GitHub Actions

Files: `.github/workflows/*.yml`. Linters: `actionlint`, `zizmor` (online with `GH_TOKEN` adds impostor-commit and known-vulnerable-action checks), `poutine`. Action refs below are written `@vN` for readability; pin them with `scripts/pin.py` after writing.

## Skeleton (`ci.yml`)
```yaml
name: CI
on:
  pull_request:
  merge_group:            # keep even if no merge queue yet; harmless, and required once one is enabled
  push:
    branches: [main]

permissions:
  contents: read

concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with: { persist-credentials: false }
      - uses: jdx/mise-action@v2          # or the stack's setup action, see below
      - run: just check                   # the local entrypoint

  security:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      contents: read
      pull-requests: write                # dependency-review PR comment
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0, persist-credentials: false }
      - uses: gitleaks/gitleaks-action@v2
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
      - if: github.event_name == 'pull_request'
        uses: actions/dependency-review-action@v4
        with:
          fail-on-severity: high
          comment-summary-in-pr: on-failure

  workflow-lint:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v4
        with: { persist-credentials: false }
      - uses: raven-actions/actionlint@v2
      - uses: astral-sh/setup-uv@v6
      - run: uvx zizmor --format=github .github/workflows
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}

  gate:                                   # the ONLY required status check
    if: always()
    needs: [check, security, workflow-lint]
    runs-on: ubuntu-latest
    timeout-minutes: 2
    steps:
      - if: contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled')
        run: exit 1
      - run: echo "required jobs passed"
```
SAST: add CodeQL with the default setup (repo **Settings → Code security → CodeQL → Default**) rather than a workflow file; it needs no maintenance. Use a `codeql.yml` workflow only for languages that need a custom build.

## Setup steps per stack
| Stack | Setup |
|---|---|
| any (mise) | `jdx/mise-action@v2` (installs `[tools]` from `mise.toml`, caches) |
| pnpm | `pnpm/action-setup@v4` (reads `packageManager`; do not also pass `version:`) then `actions/setup-node@v4` with `node-version-file: .nvmrc`, `cache: pnpm` |
| npm / yarn | `actions/setup-node@v4` with `cache: npm` / `yarn` |
| bun | `oven-sh/setup-bun@v2` |
| uv | `astral-sh/setup-uv@v6` with `enable-cache: true` |
| Python (pip/poetry) | `actions/setup-python@v5` with `python-version-file: .python-version`, `cache: pip` / `poetry` |
| Go | `actions/setup-go@v5` with `go-version-file: go.mod` |
| Rust | `dtolnay/rust-toolchain@stable` (or reads `rust-toolchain.toml`) + `Swatinem/rust-cache@v2` |
| JVM | `actions/setup-java@v4` (temurin, `cache: gradle`/`maven`) + `gradle/actions/wrapper-validation@v4` |
| Docker | `docker/setup-buildx-action@v3`, `docker/build-push-action@v6` with `cache-from/to: type=gha` (PR/CI only, not release) |

## Permissions
Top-level `permissions: contents: read` (or `{}`), widened per job:

| Job needs to | Grant |
|---|---|
| Comment on a PR | `pull-requests: write` |
| Push to GHCR | `packages: write` |
| OIDC to a cloud / trusted publishing | `id-token: write` |
| Upload SARIF | `security-events: write` |
| Build attestation | `id-token: write`, `attestations: write` |
| Create a release / push tags | `contents: write` (release job only) |

Also set **Settings → Actions → General → Workflow permissions** to read-only and untick "Allow GitHub Actions to create and approve pull requests" unless a release bot needs it.

## Pinning
`uses: actions/checkout@<40-char sha> # v4.2.2`. `scripts/pin.py` resolves and rewrites; Dependabot updates both SHA and comment. Local actions (`./.github/actions/x`) and reusable workflows in the same repo need no pin. `docker://image` refs get a digest. `container:` and `services:` images: exact tag at least, digest in release/deploy jobs.

## Dangerous triggers
- `pull_request_target`: runs with base-repo secrets and a write token on fork PRs. Never check out or run PR code in it (`github.event.pull_request.head.sha`, `head.ref`, `github.head_ref`). Use plain `pull_request`; if fork PRs need labels or comments, do that in a separate job that never checks out PR code.
- `workflow_run`: artifacts from the triggering run are untrusted data; unzip to a temp dir and never execute. Checking out `github.event.workflow_run.head_sha` for a deploy after CI on `push` is fine; after a fork PR run it is not.
- `issue_comment` / `pull_request_review_comment` bots: require `contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association)` before doing anything privileged.
- `secrets: inherit` to reusable workflows passes every secret; pass only the ones needed.
- Self-hosted runners (`runs-on: self-hosted`) only for private repos, ideally ephemeral.

## Script injection
Bad: `run: echo "${{ github.event.pull_request.title }}"` and `actions/github-script` with `script: ... ${{ github.event.comment.body }}`. Good:
```yaml
- env:
    TITLE: ${{ github.event.pull_request.title }}
  run: echo "Title: $TITLE"
```
Untrusted: `github.event.{issue,pull_request,comment,review,review_comment,discussion,head_commit,commits,workflow_run,pages}.*` text fields, `github.head_ref`, and `inputs.*` on shared repos.

## Required checks: rulesets (current) instead of classic protection
Ask before running. Requires admin; private repos need GitHub Pro/Team.
```bash
gh api -X POST repos/OWNER/REPO/rulesets --input - <<'JSON'
{
  "name": "main",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    { "type": "pull_request", "parameters": {
        "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": false,
        "require_code_owner_review": false, "require_last_push_approval": false,
        "required_review_thread_resolution": true } },
    { "type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": true,
        "required_status_checks": [ { "context": "gate" } ] } }
  ]
}
JSON
```
Path filters: never put `paths:` on the `pull_request` trigger of a workflow whose job is required; filter inside with `dorny/paths-filter` and let `gate` pass on skipped jobs.

## Gotchas
- `dependency-review-action` works on public repos; private repos need GitHub Advanced Security / Code Security, otherwise it fails. On private repos without it use `osv-scanner` or the stack's audit command.
- `gitleaks-action` needs a free `GITLEAKS_LICENSE` for organization-owned repos; personal repos do not. Alternative: run the `gitleaks` binary, or enable secret scanning + push protection.
- Scheduled workflows are disabled after 60 days without repository activity.
- Fork PRs from first-time contributors need approval to run (Settings → Actions → "Require approval for all outside collaborators" is safer).
- Cache scope: PR caches are readable by later main runs of the same key prefix only through restore-keys; release jobs should not use `cache:` / `type=gha` at all.

## Deploy specifics
- `environment: production` with required reviewers and deployment branch/tag rules; environment secrets.
- `concurrency: { group: deploy-production, cancel-in-progress: false }`.
- OIDC: `aws-actions/configure-aws-credentials@v4` (`role-to-assume`), `google-github-actions/auth@v2` (Workload Identity Federation), `azure/login@v2` (federated credential). Restrict the cloud trust policy `sub` to `repo:OWNER/REPO:environment:production`.
- Attestations: `actions/attest-build-provenance@v2` after pushing an image or building a binary.

## Dependabot (`.github/dependabot.yml`)
```yaml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule: { interval: weekly }
    groups:
      actions: { patterns: ["*"] }
  - package-ecosystem: npm        # pip, uv, cargo, gomod, docker, ...
    directory: /
    schedule: { interval: weekly }
    cooldown: { default-days: 3 }
    groups:
      minor-and-patch: { update-types: [minor, patch] }
```
