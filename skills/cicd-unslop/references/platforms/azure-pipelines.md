# Azure Pipelines

> Light page: checked against documentation, poutine and this skill's audit, not against a live organization.

File: `azure-pipelines.yml` (and template files). Linters: poutine, this skill's audit. Updates: Renovate (`azure-pipelines` manager).

| Principle | Azure Pipelines |
|---|---|
| Reusable steps | Tasks are versioned by major only (`NodeTool@0`) and cannot be SHA-pinned: allow only Microsoft and reviewed marketplace extensions. Templates from other repos: `resources.repositories` with `ref: refs/tags/<exact tag>` on a repo where tags are protected. |
| Token scope | Organization/project settings: "Limit job authorization scope to current project" and "Protect access to repositories in YAML pipelines" on. |
| Short-lived cloud auth | Service connections using **workload identity federation**, not secrets. Do not tick "Grant access permission to all pipelines"; authorize per pipeline. |
| Secrets | Variable groups linked to Key Vault; secret variables are not passed to fork builds (keep "Make secrets available to builds of forks" off). |
| Fork PRs | Keep "Require a team member's comment before building a pull request" on for public projects. |
| Timeouts | `timeoutInMinutes` on every job. |
| Checkout | `persistCredentials: false` (default); `fetchDepth` explicit. |
| One deploy at a time | Environment "Exclusive lock" check. |
| Approvals | Environments → Approvals and checks (approvals, branch control, business hours). |
| Hidden failures | `continueOnError: true`, `condition: always()` on gate steps, `\|\| true`. |

## Skeleton
```yaml
trigger: { branches: { include: [main] } }
pr: { branches: { include: ['*'] } }
pool: { vmImage: ubuntu-latest }
jobs:
  - job: check
    timeoutInMinutes: 15
    steps:
      - checkout: self
        persistCredentials: false
      - task: NodeTool@0
        inputs: { versionSource: fromFile, versionFilePath: .nvmrc }
      - script: corepack enable && pnpm install --frozen-lockfile
      - script: pnpm lint && pnpm exec tsc --noEmit && pnpm test && pnpm build
```
Required checks: Repos → Branch policies → Build validation (required) on `main`.

## poutine `untrusted_checkout_exec`
poutine reports this when a PR-triggered pipeline runs package-manager or build commands on the PR's code. Azure triggers PR builds by default when `pr:` is omitted. Resolve it in this order:
1. Fork PRs build without secrets ("Make secrets available to builds of forks" off) and need a team member's comment: then the finding is accepted risk. Record it in `.poutine.yml` under `skip:` with the rule, path and a comment giving the reason, and report it as kept.
2. Otherwise restrict `pr:` to trusted branches or turn fork builds off.
