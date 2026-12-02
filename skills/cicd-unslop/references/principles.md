# Principles (platform-neutral)

Each section names the failure it prevents. Platform pages show the syntax.

## 1. Required checks that cannot hang
- **Path filters on a required check** skip the pipeline for PRs that touch nothing in those paths, so the required check never reports and the PR never merges. Fix: run the pipeline on every PR, decide inside it what to run, and make one always-running **gate job** (needs all others, succeeds when they succeeded or were skipped on purpose) the only required check.
- **Merge queues / merge trains** run the pipeline on a temporary merge ref with its own trigger (`merge_group` on GitHub, merged-results pipelines on GitLab). If the pipeline does not listen for it, every merge waits forever.
- **Renamed jobs** silently drop out of required checks. When renaming a required job, update the protection rule in the same change and tell the user.

## 2. Secrets
- Prefer no secret at all: OIDC / workload identity for clouds, trusted publishing for registries.
- Where a secret is needed: scope it to one service and the least permission, store it on the protected environment or protected branch that uses it, and rotate on any suspected exposure.
- Fork PRs get no secrets. Code from the PR must never run in a context that has them.
- Never print secrets; avoid `set -x` around their use; never pass them as command-line arguments where process listings or logs capture them (use env vars or stdin).
- Treat package-registry publish tokens and the CI platform token as production credentials: worms like Shai-Hulud (npm, 2025) spread by stealing exactly these from CI.

## 3. Third-party code in the pipeline
- Every reusable step is someone else's code running with your token. Pin to a commit SHA (or exact version where SHAs are not supported) and update through Dependabot/Renovate so changes arrive as reviewable PRs.
- A SHA can come from a fork of the repository ("impostor commit"). The GitHub audit checks this only when online with a token; elsewhere, pin SHAs you obtained from the upstream repo's own tags.
- Pin container images by digest for release and deploy jobs. Exact tags are acceptable for CI-only jobs; `latest` or no tag never.
- `curl | sh` installers: pin a version and verify a checksum, or use the platform's setup step.

## 4. Runners
- Hosted runners are ephemeral; prefer them.
- Self-hosted runners must never run jobs from public repositories or fork PRs: anyone can open a PR that runs code on the machine and persists between jobs. Use them for private repos only, ideally ephemeral (one job per runner, e.g. actions-runner-controller, GitLab autoscaling).
- Do not run privileged containers or mount the Docker socket unless a job builds images and the runner is dedicated to that.

## 5. Caches and artifacts
- Caches written by PR jobs can be poisoned. Release and deploy jobs either use no cache or a cache scope PR jobs cannot write (protected-branch-only keys).
- Artifacts from untrusted runs are data: never execute them in a privileged job.
- Set artifact retention; do not keep build outputs containing env files.

## 6. Tests in CI
- Zero tests collected is a failure.
- Flaky tests: a retry policy may exist only as an explicit, logged retry (for example Playwright `retries: 2` in CI with the flake reported); never `|| true`. A test that flakes twice in a week goes to a quarantine list with an issue link and an owner, and the quarantine list is reviewed.
- Diff coverage on PRs (`diff-cover`, Codecov/Coveralls patch targets) catches untested new code better than a global percentage.
- Mutation testing (Stryker, mutmut, cargo-mutants, PIT) nightly on core modules shows whether tests would catch a real bug. Report-only.
- E2E: a few critical flows, separate job, artifacts (traces, screenshots) uploaded only on failure.

## 7. Scheduled pipelines
- GitHub disables scheduled workflows after 60 days without repository activity; other platforms keep them but nobody looks. Send failures somewhere a human sees (issue, chat webhook) and check the last run date when auditing.

## 8. Review aids (never gates)
- PR size warning above ~400 changed lines.
- AI code review (Claude Code Action, CodeRabbit, GitLab Duo) is extra signal; never a required check, never allowed to approve or merge.

## 9. Supply-chain hygiene outside the pipeline file
- Lockfile committed; install with the frozen flag.
- New dependency names checked against the registry before adding (AI assistants invent plausible package names, and attackers register them: "slopsquatting").
- npm: pnpm 10+ blocks dependency lifecycle scripts by default; with npm use `--ignore-scripts` where the project allows.
- OpenSSF Scorecard (public repos) gives an outside view of the same controls.
