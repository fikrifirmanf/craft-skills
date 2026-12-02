# GitLab CI/CD

Files: `.gitlab-ci.yml` plus local includes. Linters: `glab ci lint` (uses the API, needs `glab auth login`), this skill's audit (main line of defence: poutine's GitLab rules are narrow), `gitlab-ci-local` to run jobs locally. Updates: Renovate (Dependabot is GitHub-only).

## Skeleton
```yaml
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH && $CI_OPEN_MERGE_REQUESTS   # no duplicate branch + MR pipelines
      when: never
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
    - if: $CI_COMMIT_TAG
  auto_cancel:
    on_new_commit: interruptible

default:
  image: node:22.12-slim          # exact tag; digest in deploy/release jobs
  interruptible: true
  timeout: 15m

stages: [check, security, release, deploy]

include:
  - template: Jobs/SAST.gitlab-ci.yml
  - template: Jobs/Secret-Detection.gitlab-ci.yml

check:
  stage: check
  cache:
    key: { files: [pnpm-lock.yaml] }
    paths: [.pnpm-store]
  before_script:
    - corepack enable
    - pnpm config set store-dir .pnpm-store
  script:
    - pnpm install --frozen-lockfile
    - pnpm lint
    - pnpm exec tsc --noEmit
    - pnpm test
    - pnpm build

dependency-audit:
  stage: security
  script:
    - corepack enable
    - pnpm audit --audit-level high
```
With a `mise`/`just` entrypoint, use an image that has them (or install pinned versions in `before_script` with a checksum) and call `just check`.

Templates: SAST and Secret Detection run on all tiers; Dependency Scanning and the security dashboard need Ultimate. On lower tiers use the stack's audit command or `osv-scanner`.

## Pinning
```yaml
include:
  - project: my-group/ci-templates
    ref: 4f2a9c1e0b7d3a5c8e6f1b2d4a6c8e0f1a3b5c7d   # commit SHA, never a branch
    file: /templates/node.yml
  - component: $CI_SERVER_FQDN/my-group/components/lint@1.4.2   # exact version or SHA; never ~latest or a branch
  - remote: https://example.com/ci.yml
    integrity: sha256-<base64 hash>                  # required for remote includes (GitLab 17.9+); better: vendor the file
  - template: Jobs/SAST.gitlab-ci.yml               # GitLab-shipped, versioned with the instance
```
Images: `image: node:22.12-slim@sha256:...` in release/deploy jobs; `scripts/pin.py --images` resolves digests.

## Token and variable hygiene
- **Protected variables** for anything production: they only reach pipelines on protected branches/tags. Mark them **masked** (and **hidden** where available).
- **Job token scope:** Settings → CI/CD → Job token permissions: limit which projects can use this project's `CI_JOB_TOKEN`, and keep the allowlist small.
- **Pipeline variables** bypass `inputs` validation and share the secret permission scope: set "Minimum role to use pipeline variables" to Maintainer or "No one allowed" and use `spec: inputs` for parameters.
- `CI_JOB_JWT` / `CI_JOB_JWT_V2` are removed; use `id_tokens` with an explicit audience per consumer:
```yaml
deploy:
  id_tokens:
    AWS_TOKEN:
      aud: sts.amazonaws.com
```
  Restrict the cloud trust policy on `sub` (`project_path:my-group/app:ref_type:branch:ref:main`) or on `environment`.
- Never set `CI_DEBUG_TRACE: "true"` in the file; it prints every variable, including masked ones in some contexts.

## Fork merge requests
- By default, fork MR pipelines run in the fork, without the parent project's variables.
- "Run pipeline" in the parent project for a fork MR gives fork code the parent's variables. Do it only after reading the diff, and never with protected variables reachable.

## Injection
Predefined variables an MR author controls: `CI_COMMIT_MESSAGE`, `CI_COMMIT_TITLE`, `CI_COMMIT_DESCRIPTION`, `CI_COMMIT_BRANCH`, `CI_COMMIT_REF_NAME`, `CI_COMMIT_REF_SLUG` (slug is safe), `CI_MERGE_REQUEST_TITLE`, `CI_MERGE_REQUEST_DESCRIPTION`, `CI_MERGE_REQUEST_SOURCE_BRANCH_NAME`. Quote them (`"$CI_COMMIT_TITLE"`), never pass them to `eval`, `sh -c`, `bash -c`, or interpolate them into another script language's source.
`$[[ inputs.x ]]` is substituted into the YAML before the shell runs: treat inputs of shared components as untrusted, set `options:`/`regex:` in `spec:inputs`.

## Required pipelines
- Settings → Merge requests → "Pipelines must succeed". If `rules: changes:` can produce no pipeline for an MR, the MR is blocked unless "Skipped pipelines are considered successful" is on, which also lets genuinely skipped work through. Prefer always creating the MR pipeline and putting `changes:` on individual jobs.
- Protected branches: "Allowed to push: No one" for the default branch; merge only via MR.
- Merge trains / merged results pipelines (Premium): pipelines run for `merge_train` sources; make sure `workflow:rules` allows `$CI_PIPELINE_SOURCE == "merge_request_event"` (it covers both).

## Hidden failures (audit flags)
`allow_failure: true` on a gate job, `|| true`, `when: manual` on a required job. Optional jobs carry `# cicd-unslop: allow <reason>`.

## Deploy specifics
```yaml
deploy-production:
  stage: deploy
  image: alpine:3.21@sha256:<digest>
  environment:
    name: production
    url: https://example.com
  resource_group: production      # one deploy at a time
  rules:
    - if: $CI_COMMIT_TAG
  cache: []                        # no cache in release/deploy
  id_tokens:
    DEPLOY_TOKEN:
      aud: https://example.com
  script:
    - ./scripts/deploy.sh "$IMAGE_DIGEST"
    - ./scripts/smoke.sh https://example.com
```
Protected environments with required approvals (Premium) for production. Container images: GitLab registry with `$CI_REGISTRY_IMAGE@<digest>`; SLSA provenance via `RUNNER_GENERATE_ARTIFACTS_METADATA: "true"` for artifacts.

## Caches
"Use separate caches for protected branches" (Settings → CI/CD → General pipelines) is on by default; keep it on so MR pipelines cannot poison main/tag caches. Release jobs: `cache: []`.

## Renovate
`renovate.json` with `"extends": ["config:recommended", "helpers:pinGitHubActionDigests"]` style presets; for GitLab includes add `"gitlabci-include"` manager (enabled by default) and `"minimumReleaseAge": "3 days"` for packages.
