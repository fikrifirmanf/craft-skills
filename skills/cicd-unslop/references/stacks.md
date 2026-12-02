# Per-stack commands (platform-neutral)

Use the project's own scripts first; these are defaults when one is missing. Platform pages show how to install toolchains and cache the paths listed here.

## The local entrypoint
Put the gates in one place the pipeline and the agent both call.

```just
# justfile
set shell := ["bash", "-euo", "pipefail", "-c"]

install:
    pnpm install --frozen-lockfile
lint:
    pnpm lint
typecheck:
    pnpm exec tsc --noEmit
test:
    pnpm test
build:
    pnpm build
check: install lint typecheck test build
```

`mise.toml` equivalent: `[tasks.check] depends = ["lint", "typecheck", "test", "build"]`, with `[tools]` pinning runtime versions, so CI installs the same versions with `mise install` (one setup step on every platform). Make: `.PHONY` targets with the same names.

## Node / TypeScript
| Manager | Lockfile | Frozen install | Cache path |
|---|---|---|---|
| pnpm | `pnpm-lock.yaml` | `pnpm install --frozen-lockfile` | `pnpm store path` |
| npm | `package-lock.json` | `npm ci` | `~/.npm` |
| bun | `bun.lock` / `bun.lockb` | `bun install --frozen-lockfile` | `~/.bun/install/cache` |
| yarn berry | `yarn.lock` + `.yarnrc.yml` | `yarn install --immutable` | `.yarn/cache` |
| yarn 1 | `yarn.lock` | `yarn install --frozen-lockfile` | `yarn cache dir` |

- Runtime version from `.nvmrc`, `.node-version`, `package.json#engines`, or `mise.toml`; create `.nvmrc` instead of hardcoding a version in pipeline YAML. Enable Corepack (`corepack enable`) when `packageManager` is set.
- Gates: `lint` → `tsc --noEmit` (or `typecheck` script) → `test` → `build`.
- Next.js: cache `.next/cache`; `NEXT_TELEMETRY_DISABLED=1`.
- Monorepo: `turbo run lint typecheck test build --filter=...[origin/main]`, `nx affected -t lint test build`, or `pnpm -r --filter "...[origin/main]"`; all need full git history or the base ref fetched.
- Playwright: `npx playwright install --with-deps chromium`; separate job.
- Dependency check: `npm audit --audit-level=high` / `pnpm audit --audit-level high`, or `osv-scanner scan -L <lockfile>`.

## Python
| Tool | Lockfile | Frozen install |
|---|---|---|
| uv | `uv.lock` | `uv sync --locked` |
| poetry | `poetry.lock` | `poetry check --lock && poetry install --sync` |
| pip | `requirements*.txt` | `pip install --require-hashes -r requirements.txt` (generate with `uv pip compile --generate-hashes` or `pip-compile`) |

- Version from `.python-version`.
- Gates: `ruff format --check .` → `ruff check .` → `mypy` / `pyright` → `pytest -q` (pytest exits 5 when no tests are collected; keep it a failure).
- Dependency check: `pip-audit` or `uvx pip-audit`.

## Go
- Version from `go.mod` (`toolchain` line).
- Gates: `test -z "$(gofmt -l .)"` → `go vet ./...` → `golangci-lint run` → `go test -race -count=1 ./...` → `go build ./...`.
- `go mod tidy && git diff --exit-code go.mod go.sum`.
- Dependency check: `govulncheck ./...`.

## Rust
- Toolchain from `rust-toolchain.toml`.
- Gates: `cargo fmt --all --check` → `cargo clippy --all-targets --all-features --locked -- -D warnings` → `cargo test --locked` (or `cargo nextest run --locked`).
- Cache: `~/.cargo/registry`, `~/.cargo/git`, `target/` (or sccache).
- Dependency check: `cargo deny check` (advisories, licences, bans) or `cargo audit`.
- wasm: `rustup target add wasm32-unknown-unknown && cargo check --target wasm32-unknown-unknown`.

## JVM (Java / Kotlin)
- Gradle: verify the wrapper (`gradle/actions/wrapper-validation` on GitHub, or checksum check elsewhere), then `./gradlew check build --no-daemon`. Never `-x test`.
- Maven: `./mvnw -B -ntp verify`. Never `-DskipTests` or `-Dmaven.test.skip`.
- Dependency check: OWASP `dependency-check`, `osv-scanner`.

## PHP
- `composer validate --strict` → `composer install --no-interaction --prefer-dist` (fails if `composer.lock` is out of date only with `composer validate`; keep both) → `vendor/bin/phpstan analyse` → `vendor/bin/phpunit` (or Pest).
- Dependency check: `composer audit`.

## Ruby
- `bundle config set frozen true && bundle install` → `bundle exec rubocop` → `bundle exec rspec` (or `rails test`).
- Dependency check: `bundle exec bundle-audit check --update`; Rails: `brakeman` as SAST.

## .NET
- `dotnet restore --locked-mode` (needs `packages.lock.json`, enabled by `RestorePackagesWithLockFile`) → `dotnet format --verify-no-changes` → `dotnet build --no-restore -warnaserror` → `dotnet test --no-build`.
- Dependency check: `dotnet list package --vulnerable --include-transitive` (fail on output).

## Deno
- `deno fmt --check` → `deno lint` → `deno check .` → `deno test` with `--frozen` lockfile flag.

## Elixir
- `mix deps.get --check-locked` → `mix format --check-formatted` → `mix compile --warnings-as-errors` → `mix credo --strict` → `mix test`.
- Dependency check: `mix hex.audit`, `mix deps.audit` (mix_audit).

## Docker
- `hadolint Dockerfile`.
- PR: build only. Main/tag: build once, push tagged with the commit SHA, deploy by digest.
- Scan: `trivy image --exit-code 1 --severity CRITICAL,HIGH --ignore-unfixed <image>`.
- Base images pinned by digest in the Dockerfile (`FROM node:22-slim@sha256:...`), updated by Dependabot/Renovate.

## Godot
- Pinned Godot version (container like `barichello/godot-ci:<version>` or the official headless binary, checksum-verified).
- `godot --headless --import` → GUT tests `godot --headless -s addons/gut/gut_cmdln.gd -gexit` → `godot --headless --export-release "<preset>" build/<file>`.
- `gdlint`, `gdformat --check` (gdtoolkit).

## Roblox / Luau
- Toolchain from `rokit.toml` (or aftman/foreman).
- `stylua --check src` → `selene src` → `luau-lsp analyze --definitions=<types> src` → `rojo build -o build.rbxl`.
- Tests via Open Cloud Luau execution or `run-in-roblox` on a self-hosted macOS/Windows runner (private repos only); mark optional if unavailable.
- Publishing uses an Open Cloud API key stored on the protected production environment.

## Mobile
- Expo: `npx expo-doctor`, typecheck, tests; builds via `eas build --non-interactive --no-wait` with `EXPO_TOKEN` on the protected environment.
- Flutter: `dart format --set-exit-if-changed .` → `flutter analyze` → `flutter test`.
- iOS: `xcodebuild test` on macOS runners; signing via fastlane match only in protected release jobs.
- Android: `./gradlew lint test assembleDebug` with wrapper validation.
