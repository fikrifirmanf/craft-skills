# CircleCI

> Light page: checked against documentation and this skill's audit only, not against a live project.

File: `.circleci/config.yml`. Linter: `circleci config validate` (CLI; resolving orbs needs network). Updates: Renovate (`circleci` manager handles orbs and images).

| Principle | CircleCI |
|---|---|
| Reusable steps | Orbs pinned to an exact version: `node: circleci/node@7.1.0`. Never `@volatile` or major-only. Organization setting: disallow uncertified/third-party orbs unless reviewed. |
| Images | `cimg/node:22.12` exact tag; digest in deploy jobs. |
| Short-lived cloud auth | `$CIRCLE_OIDC_TOKEN_V2` with the cloud trust restricted on project id and context. |
| Secrets | Contexts with **security group** and **project/expression restrictions** (e.g. only `main` branch can use `production`). Never project-level env vars for production. |
| Fork PRs | Project settings: keep "Pass secrets to builds from forked pull requests" **off**. |
| Timeouts | `no_output_timeout` on long steps; plan-level max job time. Add explicit `timeout` in scripts for network calls. |
| One deploy at a time | Serial groups (`serial-group:` on the job) for deploy jobs. |
| Hidden failures | `\|\| true`, `when: always` used to keep going after failures, `circleci-agent step halt` to skip gates. |
| Approvals | `type: approval` job before production, plus context restrictions so the approval cannot be bypassed by a branch edit. |

## Skeleton
```yaml
version: 2.1
orbs:
  node: circleci/node@7.1.0
jobs:
  check:
    docker: [{ image: cimg/node:22.12 }]
    steps:
      - checkout
      - node/install-packages: { pkg-manager: pnpm }
      - run: pnpm lint && pnpm exec tsc --noEmit && pnpm test && pnpm build
workflows:
  ci:
    jobs:
      - check
```
Required checks: GitHub/Bitbucket branch protection on the `ci/circleci: check` status.
