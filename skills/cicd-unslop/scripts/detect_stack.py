#!/usr/bin/env python3
"""Detect a repo's CI platform(s), stacks (root and monorepo packages), package managers, scripts,
version files, deploy hints and existing pipeline files. Prints JSON.

Usage: detect_stack.py [REPO]
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cicd_common import find_pipeline_files, has_update_bot  # noqa: E402

SKIP_DIRS = {"node_modules", ".git", "target", "dist", "build", ".next", ".venv", "venv", "vendor", ".turbo",
             "coverage", "__pycache__", ".gradle", "Pods", ".dart_tool", "tests", "fixtures", "examples"}
MARKERS = {
    "package.json": "node", "deno.json": "deno", "deno.jsonc": "deno",
    "pyproject.toml": "python", "requirements.txt": "python", "setup.py": "python",
    "go.mod": "go", "Cargo.toml": "rust", "pom.xml": "jvm-maven", "build.gradle": "jvm-gradle",
    "build.gradle.kts": "jvm-gradle", "composer.json": "php", "Gemfile": "ruby", "mix.exs": "elixir",
    "pubspec.yaml": "flutter", "Package.swift": "swift", "project.godot": "godot",
    "default.project.json": "roblox", "rokit.toml": "roblox", "Dockerfile": "docker",
}
LOCKS = {
    "node": [("pnpm-lock.yaml", "pnpm"), ("bun.lock", "bun"), ("bun.lockb", "bun"), ("yarn.lock", "yarn"),
             ("package-lock.json", "npm")],
    "python": [("uv.lock", "uv"), ("poetry.lock", "poetry"), ("Pipfile.lock", "pipenv"), ("requirements.txt", "pip")],
    "php": [("composer.lock", "composer")],
    "ruby": [("Gemfile.lock", "bundler")],
    "rust": [("Cargo.lock", "cargo")],
    "go": [("go.sum", "go modules")],
    "deno": [("deno.lock", "deno")],
    "elixir": [("mix.lock", "mix")],
}
NODE_FRAMEWORKS = ("next", "vite", "react", "vue", "svelte", "@sveltejs/kit", "astro", "nuxt", "remix", "expo",
                   "react-native", "typescript", "vitest", "jest", "@playwright/test", "turbo", "nx", "prisma",
                   "drizzle-orm", "@supabase/supabase-js", "hono", "express", "fastify", "@nestjs/core")


def read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def walk(root: Path, depth: int):
    out = []

    def rec(d: Path, level: int):
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for e in entries:
            if e.is_dir():
                if level < depth and e.name not in SKIP_DIRS and not e.name.startswith("."):
                    rec(e, level + 1)
            elif e.name in MARKERS or e.suffix in (".csproj", ".sln", ".fsproj"):
                out.append(e)
    rec(root, 0)
    return out


def describe(dirpath: Path, root: Path, markers):
    stacks = sorted({MARKERS.get(m.name) or "dotnet" for m in markers})
    info = {"path": str(dirpath.relative_to(root)) or ".", "stacks": stacks, "package_managers": {}}
    for st in stacks:
        key = "node" if st == "node" else st
        for lock, mgr in LOCKS.get(key, []):
            if (dirpath / lock).exists():
                info["package_managers"][st] = mgr
                break
        else:
            if st in ("node", "python", "php", "ruby", "rust", "deno", "elixir"):
                info["package_managers"][st] = "NO LOCKFILE (create and commit one before CI)"
    if "node" in stacks:
        pkg = read_json(dirpath / "package.json")
        info["scripts"] = sorted(pkg.get("scripts", {}).keys())
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        info["frameworks"] = [n for n in NODE_FRAMEWORKS if n in deps]
        if pkg.get("packageManager"):
            info["packageManager"] = pkg["packageManager"]
    return info


def git_host(root: Path):
    cfg = root / ".git" / "config"
    try:
        text = cfg.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"url\s*=\s*(?:https?://|ssh://)?(?:[^@\s/]+@)?([^:/\s]+)", text)
    return m.group(1) if m else None


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    markers = walk(root, 3)
    by_dir = {}
    for m in markers:
        by_dir.setdefault(m.parent, []).append(m)
    packages = [describe(d, root, ms) for d, ms in sorted(by_dir.items(), key=lambda kv: (len(kv[0].parts), str(kv[0])))]
    root_pkg = next((p for p in packages if p["path"] == "."), None)
    workspace = any((root / f).exists() for f in ("pnpm-workspace.yaml", "turbo.json", "nx.json", "lerna.json", "go.work")) \
        or bool(read_json(root / "package.json").get("workspaces")) \
        or "[workspace]" in ((root / "Cargo.toml").read_text(encoding="utf-8") if (root / "Cargo.toml").exists() else "")
    pipelines = find_pipeline_files(root)
    host = git_host(root)
    host_ci = {"github.com": "github-actions", "gitlab.com": "gitlab", "bitbucket.org": "bitbucket",
               "codeberg.org": "forgejo-gitea", "dev.azure.com": "azure", "ssh.dev.azure.com": "azure"}.get(host or "")
    print(json.dumps({
        "root": str(root),
        "ci_platforms": sorted(pipelines) or [],
        "git_host": host,
        "suggested_platform": (sorted(pipelines) or [host_ci or "ASK THE USER"])[0],
        "pipeline_files": {k: [str(p.relative_to(root)) for p in v] for k, v in pipelines.items()},
        "monorepo": workspace or len(packages) > 1,
        "root_package": root_pkg or {"path": ".", "stacks": [], "package_managers": {}},
        "packages": [p for p in packages if p["path"] != "."],
        "local_check": [f for f in ("justfile", "Justfile", "Makefile", "Taskfile.yml", "mise.toml", ".mise.toml",
                                    "lefthook.yml", ".pre-commit-config.yaml", ".husky") if (root / f).exists()],
        "version_files": [f for f in (".nvmrc", ".node-version", ".python-version", "rust-toolchain.toml",
                                      ".tool-versions", "mise.toml", ".ruby-version", "global.json") if (root / f).exists()],
        "deploy_hints": [f for f in ("vercel.json", "fly.toml", "wrangler.toml", "wrangler.jsonc", "netlify.toml",
                                     "render.yaml", "railway.json", "railway.toml", "supabase/config.toml", "app.yaml",
                                     "docker-compose.yml", "compose.yaml", "Procfile", "eas.json") if (root / f).exists()],
        "has_update_bot": has_update_bot(root),
        "is_git": (root / ".git").exists(),
    }, indent=2))


if __name__ == "__main__":
    main()
