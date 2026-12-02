# Craft Skills

Agent skills for web design, diagrams, interactive runtimes, motion graphics, frontend and backend code, backend architecture, mobile apps, tests, and copy.

Each skill lives in its own folder under `skills/`. Install the whole collection or pick the skills you need.

## Skills

| Skill | What it covers |
|---|---|
| [design-craft](skills/design-craft/SKILL.md) | Visual direction, responsive layout, and theming for standalone pages and embedded artifacts. |
| [diagram-craft](skills/diagram-craft/SKILL.md) | Architecture, data flow, and state diagrams in SVG, Mermaid, or text, according to the target renderer. |
| [runtime-craft](skills/runtime-craft/SKILL.md) | Browser and host choices for state, persistence, live data, and integrations. |
| [rich-ui](skills/rich-ui/SKILL.md) | Type, layout, color, tokens, and visual review. Small fixes use a shorter workflow. |
| [motion-graphic-design](skills/motion-graphic-design/SKILL.md) | Kinetic type, product films, animated explainers, 3D demonstrations, and rendering checks. |
| [ui-unslop](skills/ui-unslop/SKILL.md) | Web UI consistency, accessibility, contrast, and interaction states. |
| [frontend-unslop](skills/frontend-unslop/SKILL.md) | React, Next.js, TypeScript, and Tailwind implementation checks. |
| [backend-unslop](skills/backend-unslop/SKILL.md) | API validation, database queries, error handling, and backend reliability. |
| [architecture-unslop](skills/architecture-unslop/SKILL.md) | Choosing a backend architecture from an explained menu, recording it as an ADR, scaffolding one example slice, and checking layer boundaries. |
| [mobile-unslop](skills/mobile-unslop/SKILL.md) | iOS, Android, React Native, and Flutter implementation checks. |
| [test-unslop](skills/test-unslop/SKILL.md) | Tests that check behavior and fail when that behavior breaks. |
| [copy-unslop](skills/copy-unslop/SKILL.md) | Specific product copy and microcopy in English and Bahasa Indonesia. |
| [cicd-unslop](skills/cicd-unslop/SKILL.md) | CI/CD on GitHub Actions, GitLab CI, Bitbucket, CircleCI, Azure Pipelines, Forgejo/Gitea, Woodpecker and Jenkins: required gates, pinned dependencies, least privilege, no faked green builds, releases and PaaS deploys. |

`rich-ui` guides visual decisions. `ui-unslop` checks web UI rules. Their scopes overlap; install only what fits your workflow.

`architecture-unslop` asks before it builds. It recommends an architecture from the user's description (Layered/MVC, Hexagonal, Clean, Modular Monolith, Microservices, Vertical Slice, with DDD, CQRS, Event Sourcing or Event-Driven add-ons), lets the user pick or type their own, saves the choice to `docs/adr/`, and scaffolds the folders with one working slice in TypeScript, Python, Go, Rust, Java/Kotlin, C#, PHP or Ruby. `backend-unslop` covers the line-level rules inside that structure.

`motion-graphic-design` covers authored animation sequences, from storyboards through export. It includes references for choreography, 3D scenes, rendering, and [the sources studied](skills/motion-graphic-design/references/sources.md).

## Install

Requires Bash and Python 3.8 or later. The Python installer uses the standard library.

```bash
git clone https://github.com/fikrifirmanf/craft-skills.git
cd craft-skills
./install.sh
```

By default, this copies all skills into `~/.agents/skills`, the shared personal skill directory used by Codex. For Claude Code:

```bash
./install.sh --target claude
```

| Option | Destination |
|---|---|
| `--target agents` | `~/.agents/skills` (default) |
| `--target codex` | `~/.agents/skills` |
| `--target claude` | `~/.claude/skills` |
| `--target all` | Both shared and Claude Code directories |
| `--dir PATH` | A custom skill directory |

See the official [Codex skill documentation](https://learn.chatgpt.com/docs/build-skills) and [Claude Code skill documentation](https://code.claude.com/docs/en/skills) for discovery and invocation details.

For another coding agent, use `--dir PATH` to copy the skills into its configured skill directory. If the agent lacks skill discovery, point it directly to the relevant `SKILL.md` in this checkout and keep its companion files accessible.

### Choose skills or preview an install

```bash
./install.sh --list
./install.sh --skill rich-ui
./install.sh --skill motion-graphic-design
./install.sh --skill frontend-unslop --skill test-unslop --target claude
./install.sh --target all --dry-run
./install.sh --dir ../my-project/.agents/skills --skill rich-ui
```

Installs are copies. Editing this checkout does not change installed copies. Installs leave out test data, tests, and Python caches.

For example, ask your agent:

```text
Use $motion-graphic-design to create a 15-second product launch animation.
```

### Update installed copies

```bash
git pull --ff-only
./install.sh --force
```

Existing skill folders are preserved unless you pass `--force`. An update first copies the new skill to a staging directory, then moves the old folder into `.craft-skills-backups/` beside the destination skill directory. The installer prints each backup path. To restore a backup, move the current installed folder aside and put the backup back at its original path.

Use the same target and skill options when updating a selected installation. The installer does not change agent settings or configure MCP servers.

## Companion tools

The three `*-craft` skills work from their `SKILL.md` files without a companion server. Browser previews, publishing, and hosted integrations depend on the target environment. The design and runtime skills include optional Claude Artifact references for that destination.

`rich-ui` includes local Python checks for design documents, contrast, and token values. Browser or simulator rendering comes from your agent environment.

`architecture-unslop` includes `find_adr.py`, which reads the saved decision, and `check_boundaries.py`, which scans imports for layer and module violations. Both use the Python standard library.

`cicd-unslop` includes `detect_stack.py`, `pin.py` and `audit_ci.py` (Python standard library). The audit runs its own rules for every supported platform and calls `actionlint`, `zizmor` and `poutine` when installed; if a tool that a detected platform requires is missing, the result is `INCOMPLETE`, never `PASS`. `pin.py` resolves GitHub refs with the GitHub CLI (`gh`), GitLab refs through the GitLab API (`GITLAB_TOKEN` for private projects) and image digests with `crane` or `docker buildx`. Kubernetes and GitOps are out of scope.

`motion-graphic-design` uses the project's animation and rendering tools, such as GSAP, Remotion, Three.js, or Blender. It has no required companion MCP server. Renderers, browsers, media tools, and assets are not bundled with the skill.

The six `*-unslop` skills listed below require their matching MCP servers for the verification tools named in their instructions. The installer copies skill files only; it does not supply these servers. Connect these tools to run the checks in each skill.

| Skill | Companion server and setup |
|---|---|
| frontend-unslop | [frontend-unslop-mcp](https://github.com/fikrifirmanf/frontend-unslop-mcp) |
| backend-unslop | [backend-unslop-mcp](https://github.com/fikrifirmanf/backend-unslop-mcp) |
| ui-unslop | [ui-unslop-mcp](https://github.com/fikrifirmanf/ui-unslop-mcp) |
| mobile-unslop | [mobile-unslop-mcp](https://github.com/fikrifirmanf/mobile-unslop-mcp) |
| test-unslop | [test-unslop-mcp](https://github.com/fikrifirmanf/test-unslop-mcp) |
| copy-unslop | [copy-unslop-mcp](https://github.com/fikrifirmanf/copy-unslop-mcp) |

Each server explains how to set it up in your agent. Without the tools, the agent cannot run those checks.

## Development

Run the test suites:

```bash
python3 -B -m unittest discover -s tests -v
python3 -B -m unittest discover -s skills/rich-ui/tests -v
python3 -B -m unittest discover -s skills/architecture-unslop/tests -v
python3 -B -m unittest discover -s skills/cicd-unslop/tests -v
bash -n install.sh
```

CI runs these commands on Linux with Python 3.10 and 3.13, and on macOS with Python 3.13.

When adding a skill, keep its folder name and frontmatter `name` identical. Include `SKILL.md` and only the scripts, references, and assets the skill needs. Keep descriptions focused on when the skill applies. The installer discovers new skill folders automatically.

MIT licensed. See [LICENSE](LICENSE).
