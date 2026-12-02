#!/usr/bin/env python3
"""Pin pipeline dependencies to immutable references.

  GitHub/Forgejo `uses: owner/repo@ref`        -> `@<sha> # <tag>`       (github.com refs, via `gh api`)
  GitLab `include: project:` + `ref:`         -> `ref: <sha>  # <ref>`   (GitLab API; GITLAB_TOKEN for private)
  GitLab `component: host/group/proj/name@v`  -> `@<sha> # <v>`         (--components)
  Images `image:` / `container:` / `docker://` -> `name:tag@sha256:...`  (--images; crane or docker buildx)

Usage: pin.py [--check] [--images] [--components] [--gitlab-host HOST] [REPO_DIR | FILE ...]
  --check   report what is unpinned and exit 1 if anything is; change nothing.
Never type a SHA or digest by hand: this script reads them from the source of truth.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cicd_common import SHA40, children, find_pipeline_files, image_status, is_content, item_fields, list_items  # noqa: E402

USES = re.compile(r"^(?P<pre>\s*(?:-\s+)?uses:\s*)(?P<q>['\"]?)(?P<ref>[^\s'\"#]+)(?P=q)(?P<rest>\s*(#.*)?)$")
REF_LINE = re.compile(r"^(?P<pre>\s*(?:-\s+)?ref:\s*)(?P<q>['\"]?)(?P<ref>[^\s'\"#]+)(?P=q)(?P<rest>\s*(#.*)?)$")
COMPONENT = re.compile(r"^(?P<pre>\s*(?:-\s+)?component:\s*)(?P<q>['\"]?)(?P<ref>[^\s'\"#]+)(?P=q)(?P<rest>\s*(#.*)?)$")
IMAGE = re.compile(r"^(?P<pre>\s*(?:-\s+)?(?:image|container):\s*)(?P<q>['\"]?)(?P<ref>[^\s'\"#{}]+)(?P=q)(?P<rest>\s*(#.*)?)$")
DOCKER_USES = re.compile(r"^(?P<pre>\s*(?:-\s+)?uses:\s*)(?P<q>['\"]?)docker://(?P<ref>[^\s'\"#]+)(?P=q)(?P<rest>\s*(#.*)?)$")


class Resolver:
    """Network-backed resolvers. Tests pass their own object with the same three methods."""

    def __init__(self, gitlab_host="gitlab.com"):
        self.gitlab_host = gitlab_host
        self.notes = []
        self._cache = {}

    def _gh(self, path):
        r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or "").strip() or f"gh api {path} failed")
        return json.loads(r.stdout)

    def action(self, repo, ref):
        key = ("a", repo, ref)
        if key in self._cache:
            return self._cache[key]
        sha = self._gh(f"repos/{repo}/commits/{urllib.parse.quote(ref, safe='')}")["sha"]
        label = ref
        if re.fullmatch(r"v?\d+(\.\d+)?", ref):
            try:
                for t in self._gh(f"repos/{repo}/tags?per_page=100"):
                    if t["commit"]["sha"] == sha and t["name"].startswith(ref) and t["name"] != ref:
                        label = t["name"]
                        break
            except RuntimeError:
                pass
        try:
            latest = self._gh(f"repos/{repo}/releases/latest")["tag_name"]
            cur, new = re.match(r"v?(\d+)", ref), re.match(r"v?(\d+)", latest)
            if cur and new and int(new.group(1)) > int(cur.group(1)):
                self.notes.append(f"NOTE {repo}: newer major {latest} exists (pinned {label}); "
                                  f"read its changelog, bump the ref, and pin again")
        except (RuntimeError, KeyError):
            pass
        if re.fullmatch(r"main|master|develop|trunk|HEAD", ref):
            self.notes.append(f"NOTE {repo}@{ref} is a branch; pinned its current commit, prefer a release tag")
        self._cache[key] = (sha, label)
        return sha, label

    def gitlab(self, host, project, ref):
        host = host or self.gitlab_host
        url = f"https://{host}/api/v4/projects/{urllib.parse.quote(project, safe='')}/repository/commits/{urllib.parse.quote(ref, safe='')}"
        req = urllib.request.Request(url, headers={"User-Agent": "cicd-unslop-pin"})
        token = os.environ.get("GITLAB_TOKEN")
        if token:
            req.add_header("PRIVATE-TOKEN", token)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)["id"]
        except Exception as e:  # noqa: BLE001 - report any network/API failure as unresolved
            raise RuntimeError(f"{host} {project}@{ref}: {e}")

    def image(self, ref):
        if shutil.which("crane"):
            r = subprocess.run(["crane", "digest", ref], capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip().startswith("sha256:"):
                return r.stdout.strip()
        if shutil.which("docker"):
            r = subprocess.run(["docker", "buildx", "imagetools", "inspect", ref, "--format", "{{json .Manifest.Digest}}"],
                               capture_output=True, text=True)
            if r.returncode == 0:
                d = r.stdout.strip().strip('"')
                if d.startswith("sha256:"):
                    return d
            raise RuntimeError((r.stderr or r.stdout).strip()[-200:] or "docker buildx imagetools failed")
        raise RuntimeError("install crane or docker (buildx) to resolve image digests")


def _sub(m, value, comment):
    rest = f" # {comment}" if comment else (m.group("rest") or "")
    return f"{m.group('pre')}{m.group('q')}{value}{m.group('q')}{rest}"


def gitlab_project_refs(lines):
    """Yield (ref_line_idx, project, ref) for top-level `include:` items that have `project:` and `ref:`."""
    for k, v, i, e in children(lines, 0, len(lines)):
        if k != "include":
            continue
        for s, end in list_items(lines, i + 1, e):
            f = item_fields(lines, s, end)
            if "project" in f and "ref" in f:
                yield f["ref"][1], f["project"][0].strip("'\""), f["ref"][0].strip("'\"")


def process(lines, resolver, kinds, check=False, gitlab_host=None):
    """Return (new_lines, report[list of (status, idx, text)])."""
    out = list(lines)
    report = []
    if "action" in kinds:
        for i, line in enumerate(lines):
            m = USES.match(line)
            if not m or not is_content(line):
                continue
            ref = m.group("ref")
            if ref.startswith(("./", "docker://")) or "@" not in ref:
                continue
            target, r = ref.rsplit("@", 1)
            if SHA40.match(r):
                continue
            host_m = re.match(r"https?://([^/]+)/(.+)$", target)
            if host_m and host_m.group(1) != "github.com":
                report.append(("SKIP", i, f"{ref}: not on github.com; resolve with `git ls-remote https://{host_m.group(1)}/"
                                         f"{'/'.join(host_m.group(2).split('/')[:2])} refs/tags/{r}`"))
                continue
            path = host_m.group(2) if host_m else target
            repo = "/".join(path.split("/")[:2])
            if check:
                report.append(("UNPINNED", i, ref))
                continue
            try:
                sha, label = resolver.action(repo, r)
            except RuntimeError as e:
                report.append(("FAILED", i, f"{ref}: {e}"))
                continue
            out[i] = _sub(m, f"{target}@{sha}", label)
            report.append(("PINNED", i, f"{ref} -> {sha[:12]} ({label})"))
    if "gl-project" in kinds:
        for ri, project, ref in gitlab_project_refs(lines):
            if SHA40.match(ref):
                continue
            if check:
                report.append(("UNPINNED", ri, f"include {project} ref {ref}"))
                continue
            try:
                sha = resolver.gitlab(gitlab_host, project, ref)
            except RuntimeError as e:
                report.append(("FAILED", ri, str(e)))
                continue
            m = REF_LINE.match(out[ri])
            out[ri] = _sub(m, sha, ref)
            report.append(("PINNED", ri, f"include {project}@{ref} -> {sha[:12]}"))
    if "gl-component" in kinds:
        for i, line in enumerate(lines):
            m = COMPONENT.match(line)
            if not m or not is_content(line) or "@" not in m.group("ref"):
                continue
            path, ver = m.group("ref").rsplit("@", 1)
            if SHA40.match(ver):
                continue
            parts = path.split("/")
            host = gitlab_host if parts[0].startswith("$") else parts[0]
            project = "/".join(parts[1:-1])
            if check:
                report.append(("UNPINNED", i, f"component {m.group('ref')}"))
                continue
            try:
                sha = resolver.gitlab(host, project, ver)
            except RuntimeError as e:
                report.append(("FAILED", i, str(e)))
                continue
            out[i] = _sub(m, f"{path}@{sha}", ver)
            report.append(("PINNED", i, f"component {m.group('ref')} -> {sha[:12]}"))
    if "image" in kinds:
        for i, line in enumerate(lines):
            m = IMAGE.match(line) or DOCKER_USES.match(line)
            if not m or not is_content(line):
                continue
            ref = m.group("ref")
            st = image_status(ref)
            if st in ("digest", "var"):
                continue
            if st in ("latest", "none"):
                report.append(("SKIP", i, f"image {ref}: set an exact tag first, then pin its digest"))
                continue
            if check:
                report.append(("UNPINNED", i, f"image {ref}"))
                continue
            try:
                digest = resolver.image(ref)
            except RuntimeError as e:
                report.append(("FAILED", i, f"image {ref}: {e}"))
                continue
            value = f"docker://{ref}@{digest}" if DOCKER_USES.match(line) else f"{ref}@{digest}"
            out[i] = _sub(m, value, None)
            report.append(("PINNED", i, f"image {ref} -> {digest[:19]}"))
    return out, report


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    check = "--check" in argv
    kinds = {"action", "gl-project"}
    if "--images" in argv:
        kinds.add("image")
    if "--components" in argv:
        kinds.add("gl-component")
    host = None
    if "--gitlab-host" in argv:
        host = argv[argv.index("--gitlab-host") + 1]
    targets = [a for n, a in enumerate(argv) if not a.startswith("--") and (n == 0 or argv[n - 1] != "--gitlab-host")]
    files = []
    for t in targets or ["."]:
        p = Path(t)
        if p.is_dir():
            for plat, fs in find_pipeline_files(p).items():
                files += fs
        elif p.is_file():
            files.append(p)
    if not files:
        print("No pipeline files found.")
        return 2
    resolver = Resolver(gitlab_host=host or "gitlab.com")
    bad = 0
    for f in files:
        text = f.read_text(encoding="utf-8")
        lines = text.splitlines()
        new, report = process(lines, resolver, kinds, check=check, gitlab_host=host or "gitlab.com")
        for status, i, msg in report:
            print(f"{status:8} {f}:{i + 1} {msg}")
            if status in ("UNPINNED", "FAILED"):
                bad += 1
        if not check and new != lines:
            f.write_text("\n".join(new) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")
    for n in resolver.notes:
        print(n, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
