# Woodpecker CI

> Light page: checked against documentation and this skill's audit only.

Files: `.woodpecker.yml` or `.woodpecker/*.yaml`. Linter: `woodpecker-cli lint`, this skill's audit.

| Principle | Woodpecker |
|---|---|
| Reusable steps | Plugins are images: pin by digest (`image: woodpeckerci/plugin-git:2.6.0@sha256:...`). |
| Images | Exact tag, digest for deploy steps. |
| Secrets | `from_secret:`; restrict each secret to the events and images that need it (no `pull_request` event for deploy secrets). |
| Fork PRs | Keep the repository untrusted; approval required for fork PRs. |
| Privileged | `privileged: true` only for plugins on the server's allowlist; never for PR steps. |
| Timeouts | Repository timeout setting; explicit timeouts in scripts. |
| Hidden failures | `failure: ignore`, `\|\| true`, `when: status: [success, failure]` on gates. |

## Skeleton
```yaml
when:
  - event: [pull_request, push]
    branch: main
steps:
  - name: check
    image: node:22.12-slim
    commands:
      - corepack enable
      - pnpm install --frozen-lockfile
      - pnpm lint && pnpm exec tsc --noEmit && pnpm test && pnpm build
```
