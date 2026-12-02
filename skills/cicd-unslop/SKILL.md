---
name: cicd-unslop
description: Builds and audits robust, secure CI/CD pipelines on any platform (GitHub Actions, GitLab CI, Bitbucket Pipelines, CircleCI, Azure Pipelines, Forgejo/Gitea Actions, Woodpecker, Jenkins) for any stack. Detects the platform and stack, writes thin pipeline files that call one local check command, enforces required gates, least privilege, pinned dependencies and short-lived deploy credentials, blocks hidden failures, then verifies with platform linters and its own audit. Covers CI, releases and deploys to PaaS/VPS targets; not Kubernetes/GitOps internals. Trigger whenever creating, editing or reviewing pipeline files (.github/workflows, .gitlab-ci.yml, bitbucket-pipelines.yml, .circleci, azure-pipelines.yml, .woodpecker, Jenkinsfile), setting up CI/CD, releases, deploys, Dependabot/Renovate, branch protection, or when CI is slow, flaky or failing.
---

# CI/CD Anti-Slop Protocol

In AI-assisted projects the pipeline is the reviewer that does not trust the code. It only works if it cannot be bypassed, cannot be hijacked, and fails when something is wrong. The rules below hold on every platform; `references/platforms/<platform>.md` translates them into that platform's syntax.

**Scope:** CI gates, releases (build once, version, publish with provenance) and deploys to PaaS or VPS targets, ending at "a verified artifact runs at a URL and passed a smoke test". Kubernetes manifests, Helm and GitOps controllers are out of scope; for those, stop at "image pushed by digest" and say so.

## 0. Detect before writing
1. Run `python3 -I <this skill>/scripts/detect_stack.py <repo>`. It prints the CI platform(s), stacks (root and monorepo packages), package managers, scripts, version files, deploy hints and existing pipeline files.
2. Read `references/principles.md` once per task, then `references/platforms/<platform>.md` for each detected platform, and `references/stacks.md` for the commands.
3. If pipeline files already exist, audit them first (§6) and fix in place. Do not replace a working pipeline wholesale without saying why.
4. No platform detected: ask which one hosts the repo (one question). Default to the git host's own CI.

## 1. Thin pipeline, one local entrypoint (DEFAULT)
- The repo gets one command that runs every gate: `just check`, `mise run check`, `make check` or a `check` script. Reuse what exists; do not create a second way to run lint or tests.
- The pipeline file only does platform work: checkout, toolchain setup, cache, secrets, then calls that command (or its sub-steps, for parallel jobs). Logic lives in the repo, so the agent reproduces CI locally and a platform move rewrites ~30 lines.
- Use Dagger only for multi-service builds that need containers composed in code; say why when you choose it.

## 2. Required gates (HARD RULES)
| Gate | Fails when |
|---|---|
| Install with frozen lockfile | lockfile missing or stale (catches packages an AI added but never installed, and invented names) |
| Format + lint | style drift, dead code |
| Typecheck / compile | invented APIs, wrong signatures |
| Tests | behaviour broken; zero tests collected also fails (`test-unslop`) |
| Build | production build breaks |
| Secret scan | committed credentials (gitleaks or the platform's scanner) |
| Dependency check | new dependency has a known high/critical vuln (platform dependency review, `osv-scanner`, `npm audit --audit-level=high`, `pip-audit`, `cargo deny`, `govulncheck`) |
| SAST | injection, missing auth checks, SSRF (CodeQL on GitHub, GitLab SAST template, or Semgrep anywhere) |
| Pipeline lint | the platform linter or this skill's audit finds a problem |

Then make them **required** to merge (branch protection or rulesets, protected branches, branch policies). An unrequired check is a suggestion. Read the "required checks" section of the platform page: path filters and merge queues can make required checks hang forever.

## 3. Hardening (HARD RULES)
- **Least privilege:** the pipeline token is read-only by default; widen per job, only for what that job does.
- **Pin everything that can change under you:** reusable steps (actions, includes, components, orbs, pipes, shared libraries) to a commit SHA or exact version; container images to a digest (`image@sha256:...`) for release and deploy jobs, at least to an exact tag elsewhere, never `latest`. Use `scripts/pin.py`; never type a SHA or digest from memory. When it prints `NOTE ... newer major`, read the changelog, bump, and pin again.
- **Automated updates** for pinned refs (Dependabot or Renovate), with a cooldown of a few days for new package releases.
- **No untrusted input in shell code:** PR titles, branch names, commit messages and comment bodies reach scripts only as environment variables, quoted, never through template interpolation or `eval`.
- **Fork and external contributions run without secrets** and never on self-hosted runners or with privileged triggers. Read the platform page's "dangerous triggers" section before using any trigger that runs with the base repository's secrets.
- **Short-lived deploy credentials:** OIDC / workload identity to cloud providers. Where a platform needs a token, scope it to one app or project and store it on a protected environment or protected branch, not as a repo-wide variable.
- **Timeouts** on every job.
- **No debug tracing that prints secrets** (`CI_DEBUG_TRACE`, `ACTIONS_STEP_DEBUG` left on, `set -x` around credential use).
- **Caches never flow into releases:** release and deploy jobs do not restore caches that PR jobs can write.

## 4. Never fake green (HARD BANS for the agent)
Never make a pipeline pass by: `|| true`, `|| exit 0`, `set +e`, `continue-on-error`, `allow_failure`, `continueOnError`, `failure: ignore`, `catchError`, `--passWithNoTests`, `-DskipTests`, removing or commenting out a step, adding `.skip`, loosening a threshold, or switching a required job to manual. Fix the cause, or tell the user the pipeline exposes a real problem. A genuinely optional job (for example a nightly report) carries `# cicd-unslop: allow <reason>` on the same or previous line; the audit then reports it as `ALLOW`.

## 5. Speed (so nobody is tempted to bypass it)
- Cancel superseded runs on the same branch or PR; never cancel deploys.
- Use the setup tool's built-in dependency cache, keyed on the lockfile.
- Run independent jobs in parallel; keep the PR critical path under ~10 minutes.
- Monorepos: run only affected packages, but keep one always-running gate job that is the required check (platform page shows how).
- Matrix only what you ship. macOS and Windows runners cost far more; use them only for jobs that need them.

## 6. Releases and deploys
Read `references/deploy.md`. In short: build once and promote the same artifact or image digest; production behind an approval or tag on a protected environment; migrations as their own backward-compatible step; smoke test after every deploy; automatic or one-command rollback; publish with provenance (npm `--provenance`, PyPI trusted publishing, build attestations).

## 7. Mandatory verification loop
Before claiming any pipeline work is done:
1. `python3 -I <this skill>/scripts/audit_ci.py <repo>`. It runs the platform linters it finds (actionlint, zizmor, poutine, `circleci config validate`) plus its own rules for every platform.
   - `PASS`: no errors and every required tool ran.
   - `FAIL`: fix every `ERROR`. Report each `WARN` you kept and why.
   - `INCOMPLETE`: no errors, but a required tool is missing. Install it (the output names it) and re-run, or report `Not verified: <tool> missing`. Never report `INCOMPLETE` as passing.
2. Run the local check command from §1 and report the real result.
3. If the user allows a push: push a branch, open a PR/MR, and watch the run (`gh run watch`, `glab ci status --live`, or the platform UI). A pipeline is not working until a real run is green. If you did not push, say `Not verified: no pipeline run yet`.

## Output
End with: files written, the audit summary line, which checks to make required, and secrets, variables or environments the user must create (names only, never values).
