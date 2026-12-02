# Forgejo / Gitea Actions

> Light page: syntax is close to GitHub Actions, so `github-actions.md` applies unless noted here. Checked with actionlint and this skill's audit, not against a live instance.

Files: `.forgejo/workflows/*.yml` (Forgejo), `.gitea/workflows/*.yml` (Gitea); both also read `.github/workflows` when no instance-specific folder exists.

Differences that matter:
- **Action source:** short `uses: actions/checkout@...` resolves against the instance's default actions URL (code.forgejo.org, gitea.com or github.com, depending on configuration). Write full URLs to be explicit: `uses: https://code.forgejo.org/actions/checkout@<sha> # v4`. Pin SHAs the same way; `scripts/pin.py` pins only github.com refs, so resolve others with `git ls-remote <url> refs/tags/<tag>`.
- **Runners are self-hosted by design.** Use container-based runner labels (docker/podman/lxc) for anything triggered by pull requests; never a `host` label. On public instances, require approval for first-time contributors.
- **`permissions:`** support and the default token scope differ by version; check your instance's docs, keep the repository/actions token read-only, and still write `permissions: contents: read` (ignored where unsupported, honoured where it is).
- **OIDC:** not available on all versions; use scoped deploy tokens on protected branches otherwise.
- **actionlint:** configure custom runner labels in `.github/actionlint.yaml` (`self-hosted-runner: labels: [docker]`) so it does not report unknown labels.
- Required checks: branch protection → "Enable status check" with the job's status context.
