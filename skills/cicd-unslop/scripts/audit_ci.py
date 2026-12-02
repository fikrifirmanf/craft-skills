#!/usr/bin/env python3
"""Audit CI/CD pipeline files on any supported platform.

Runs the external linters that are installed (actionlint, zizmor, poutine, circleci) plus cicd-unslop's
own rules for every platform, then prints one summary line:

    AUDIT PASS|FAIL|INCOMPLETE errors=N warnings=N allowed=N platforms=... tools=... missing=...

PASS        no errors and every required tool for the detected platforms ran
FAIL        at least one ERROR
INCOMPLETE  no errors, but a required tool is missing or failed (not a pass)

Usage: audit_ci.py [REPO] [--no-external] [--json]
Exit: 0 PASS, 1 FAIL, 2 no pipeline files, 3 INCOMPLETE.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cicd_common import (SHA40, SEMVER, child, children, find_pipeline_files, has_update_bot,  # noqa: E402
                         image_status, indent, is_content, item_fields, key_of, list_items,
                         script_regions, strip_comment)

REQUIRED_TOOLS = {
    "github-actions": ["actionlint", "zizmor"],
    "forgejo-gitea": ["actionlint"],
    "gitlab": ["poutine"],
    "azure": ["poutine"],
}
INSTALL_HINT = {
    "actionlint": "brew install actionlint  (or go install github.com/rhysd/actionlint/cmd/actionlint@latest)",
    "zizmor": "brew install zizmor  (or install uv: zizmor then runs through uvx)",
    "poutine": "brew install poutine",
}


@dataclass
class Finding:
    level: str      # ERROR | WARN | ALLOW
    file: str
    line: int
    rule: str
    message: str
    source: str = "cicd-unslop"


ALLOW_RE = re.compile(r"cicd-unslop:\s*allow\b\s*(.*)")


class Collector:
    def __init__(self, root: Path):
        self.root = root
        self.items = []
        self.lines_by_file = {}

    def rel(self, path: Path) -> str:
        try:
            return str(Path(path).resolve().relative_to(self.root.resolve()))
        except ValueError:
            return str(path)

    def add(self, level, path, idx, rule, msg, lines=None):
        """idx is 0-based line index or None for file-level findings."""
        if lines is not None and idx is not None:
            for j in (idx, idx - 1):
                if 0 <= j < len(lines):
                    m = ALLOW_RE.search(lines[j])
                    if m:
                        reason = m.group(1).strip().strip("-:").strip()
                        if len(reason) >= 3:
                            level, msg = "ALLOW", f"{msg} [allowed: {reason}]"
                        else:
                            msg += " [allow marker ignored: give a reason]"
                        break
        self.items.append(Finding(level, self.rel(path), (idx + 1) if idx is not None else 1, rule, msg))


# ---------------- common rules (every platform) ----------------

GATE_WORDS = re.compile(r"\b(test|tests|lint|check|typecheck|tsc|build|audit|scan|pytest|jest|vitest|mocha|"
                        r"cargo|go\s+(test|vet)|ruff|mypy|pyright|eslint|clippy|phpunit|rspec|gradlew?|mvnw?|"
                        r"dotnet|npm|pnpm|yarn|bun|make|just|mise|tox|nox|semgrep|trivy|gitleaks)\b")
HIDE_RE = re.compile(r"\|\|\s*(true|:|exit\s+0)\b|;\s*true\s*$")
SKIP_TEST_RE = re.compile(r"--passWithNoTests|-DskipTests\b|-Dmaven\.test\.skip|\bgradlew?\b.*\s-x\s+test\b|"
                          r"--exclude-task\s+test\b|pytest\b.*\s--co\b|--no-tests\b")
CURL_SH_RE = re.compile(r"(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(ba|z)?sh\b")
SSH_RE = re.compile(r"StrictHostKeyChecking\s*=?\s*no")
SECRET_RE = re.compile(r"AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_\-]{20}|"
                       r"xox[baprs]-[A-Za-z0-9-]{10,}|sk_live_[A-Za-z0-9]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
DEBUG_RE = re.compile(r"\b(CI_DEBUG_TRACE|ACTIONS_STEP_DEBUG|ACTIONS_RUNNER_DEBUG|CI_DEBUG_SERVICES)\b\s*[:=]\s*['\"]?true")
UNFROZEN = [
    (re.compile(r"\bnpm\s+(install|i)\b(?!.*(\s-g\b|--global))"), "use `npm ci`"),
    (re.compile(r"\bpnpm\s+(install|i)\b(?!.*--frozen-lockfile)(?!.*\s-g\b)"), "add `--frozen-lockfile`"),
    (re.compile(r"\byarn\s+install\b(?!.*(--immutable|--frozen-lockfile))"), "add `--immutable` (berry) or `--frozen-lockfile` (v1)"),
    (re.compile(r"\bbun\s+install\b(?!.*--frozen-lockfile)"), "add `--frozen-lockfile`"),
    (re.compile(r"\buv\s+sync\b(?!.*--(locked|frozen))"), "add `--locked`"),
    (re.compile(r"\bcomposer\s+update\b"), "use `composer install` in CI"),
]
IMAGE_LINE = re.compile(r"^\s*(?:-\s+)?(image|container|name)\s*:\s*['\"]?([^\s'\"#{}]+)")
JENKINS_IMAGE = re.compile(r"\bimage\s+['\"]([^'\"]+)['\"]")


def common_rules(c: Collector, path: Path, lines, deploy_lines=frozenset(), image_keys=("image", "container")):
    for i, raw in enumerate(lines):
        line = strip_comment(raw)
        if not line.strip():
            continue
        code = re.sub(r"\s+#\s.*$", "", line)
        if HIDE_RE.search(code):
            lvl = "ERROR" if GATE_WORDS.search(code) else "WARN"
            c.add(lvl, path, i, "hidden-failure", "failure is swallowed (`|| true` / `|| exit 0`); fix the cause", lines)
        if re.search(r"\bset\s+\+e\b", code):
            c.add("WARN", path, i, "hidden-failure", "`set +e` disables fail-fast; check exit codes explicitly", lines)
        if SKIP_TEST_RE.search(code):
            c.add("ERROR", path, i, "skipped-tests", "tests are skipped or allowed to find nothing", lines)
        if CURL_SH_RE.search(code):
            c.add("WARN", path, i, "curl-pipe-shell", "`curl | sh`: pin a version and verify a checksum", lines)
        if SSH_RE.search(code):
            c.add("ERROR", path, i, "ssh-no-hostkey", "SSH host key checking disabled; pin the host key in known_hosts", lines)
        if SECRET_RE.search(raw):
            c.add("ERROR", path, i, "hardcoded-secret", "credential committed in the pipeline file; rotate it and use a secret store", lines)
        if DEBUG_RE.search(code):
            c.add("ERROR", path, i, "debug-trace", "debug tracing enabled in the file; it can print secrets", lines)
        for rx, fix in UNFROZEN:
            if rx.search(code):
                c.add("WARN", path, i, "unfrozen-install", f"install does not enforce the lockfile: {fix}", lines)
                break
        m = IMAGE_LINE.match(code)
        ref = None
        if m and m.group(1) in image_keys:
            ref = m.group(2)
        elif m and m.group(1) == "name" and i > 0 and re.match(r"^\s*(?:-\s+)?image:\s*$", lines[i - 1]):
            ref = m.group(2)
        else:
            jm = JENKINS_IMAGE.search(code)
            if jm and path.name.startswith("Jenkinsfile"):
                ref = jm.group(1)
        dm = re.search(r"uses:\s*['\"]?docker://([^\s'\"#]+)", code)
        if dm:
            ref = dm.group(1)
        if ref:
            st = image_status(ref)
            if st in ("latest", "none"):
                c.add("ERROR", path, i, "unpinned-image", f"image `{ref}` has no fixed tag; use an exact tag or digest", lines)
            elif st == "tag" and i in deploy_lines:
                c.add("WARN", path, i, "image-not-digest", f"deploy/release image `{ref}` should be pinned by digest (scripts/pin.py --images)", lines)


DEPLOY_NAME = re.compile(r"deploy|release|publish|promote|production", re.I)


def deploy_line_set(lines, blocks):
    s = set()
    for name, start, end in blocks:
        body = "\n".join(lines[start:end])
        if DEPLOY_NAME.search(name) or re.search(r"^\s*(environment|deployment)\s*:", body, re.M):
            s.update(range(start, end))
    return s


# ---------------- GitHub Actions / Forgejo / Gitea ----------------

UNTRUSTED = re.compile(
    r"\$\{\{[^}]*\b(github\.event\.(issue|pull_request|comment|review|review_comment|discussion|discussion_comment|"
    r"head_commit|commits|pages|workflow_run|release)\b[^}]*|github\.head_ref)[^}]*\}\}")
PR_TRIGGERS = {"pull_request", "pull_request_target", "issue_comment", "pull_request_review", "pull_request_review_comment",
               "discussion_comment"}


def gha_triggers(lines):
    top = children(lines, 0, len(lines))
    for k, v, i, e in top:
        if k in ("on", "true"):
            if v:
                return {t.strip() for t in v.strip("[]").split(",") if t.strip()}, i, e, {}
            trig = {}
            for k2, v2, i2, e2 in children(lines, i + 1, e):
                trig[k2] = (i2, e2)
            items = list_items(lines, i + 1, e)
            names = set(trig) | {lines[a].strip()[1:].strip() for a, _ in items}
            return names, i, e, trig
    return set(), None, None, {}


def gha_rules(c: Collector, path: Path, lines, forgejo=False):
    text = "\n".join(lines)
    top = children(lines, 0, len(lines))
    topkeys = {k: (v, i, e) for k, v, i, e in top}
    triggers, on_i, on_e, trig_blocks = gha_triggers(lines)
    jobs = []
    if "jobs" in topkeys:
        _, ji, je = topkeys["jobs"]
        jobs = [(k, i, e) for k, v, i, e in children(lines, ji + 1, je)]
    deploy = deploy_line_set(lines, jobs)

    # permissions
    if "permissions" in topkeys:
        v, i, _ = topkeys["permissions"]
        if v.strip() == "write-all":
            c.add("ERROR", path, i, "permissions", "top-level `permissions: write-all`", lines)
        elif re.search(r"contents:\s*write", "\n".join(lines[i:topkeys['permissions'][2]])):
            c.add("WARN", path, i, "permissions", "top-level `contents: write`; grant it only to the job that needs it", lines)
    else:
        missing = [n for n, s, e in jobs if not child(lines, s + 1, e, "permissions") and not child(lines, s + 1, e, "uses")]
        if missing or not jobs:
            c.add("ERROR", path, 0, "permissions",
                  "no top-level `permissions:` and jobs without their own: " + ", ".join(missing or ["(all)"]) +
                  " (set `permissions: contents: read` at the top)", lines)
    for i, raw in enumerate(lines):
        if re.match(r"^\s+permissions:\s*write-all", raw):
            c.add("ERROR", path, i, "permissions", "job-level `permissions: write-all`", lines)

    # pinned uses
    for i, raw in enumerate(lines):
        m = re.match(r"^\s*(?:-\s+)?uses:\s*['\"]?([^\s'\"#]+)", raw)
        if not m or not is_content(raw):
            continue
        ref = m.group(1)
        if ref.startswith("./") or ref.startswith("docker://"):
            continue
        if "@" not in ref:
            c.add("ERROR", path, i, "unpinned-action", f"`{ref}` has no ref; pin to a commit SHA", lines)
            continue
        target, r = ref.rsplit("@", 1)
        if not SHA40.match(r):
            c.add("ERROR", path, i, "unpinned-action", f"`{ref}` is not pinned to a commit SHA (scripts/pin.py)", lines)

    # injection in shell / github-script
    for i in script_regions(lines, keys=("run", "script")):
        if UNTRUSTED.search(lines[i]):
            c.add("ERROR", path, i, "template-injection",
                  "attacker-controlled `${{ ... }}` expanded into code; pass it via `env:` and quote \"$VAR\"", lines)

    # triggers
    if "pull_request_target" in triggers:
        if re.search(r"github\.event\.pull_request\.head\.(sha|ref)|github\.head_ref|refs/pull/", text):
            c.add("ERROR", path, on_i or 0, "dangerous-trigger",
                  "pull_request_target checks out PR code: fork authors get your secrets and write token", lines)
        else:
            c.add("WARN", path, on_i or 0, "dangerous-trigger",
                  "pull_request_target runs with secrets on fork PRs; confirm no PR code runs (platform page)", lines)
    if "workflow_run" in triggers and "download-artifact" in text:
        c.add("WARN", path, on_i or 0, "dangerous-trigger",
              "workflow_run consuming artifacts: treat them as untrusted data, never execute them", lines)
    if triggers & {"issue_comment", "pull_request_review_comment", "discussion_comment"} and "author_association" not in text:
        c.add("WARN", path, on_i or 0, "comment-trigger",
              "comment-triggered workflow without an `author_association` check: anyone can trigger it", lines)
    for name in ("pull_request", "pull_request_target"):
        if name in trig_blocks:
            s, e = trig_blocks[name]
            if re.search(r"^\s*(paths|paths-ignore)\s*:", "\n".join(lines[s:e]), re.M):
                c.add("WARN", path, s, "required-check-paths",
                      "path filter on the PR trigger: if this workflow holds a required check, PRs that skip it can never merge; "
                      "filter inside the job and use an always-running gate job", lines)

    # per job
    pr_like = bool(triggers & PR_TRIGGERS)
    for name, s, e in jobs:
        body = lines[s:e]
        if child(lines, s + 1, e, "uses"):
            sec = child(lines, s + 1, e, "secrets")
            if sec and sec[1].strip() == "inherit":
                c.add("WARN", path, sec[2], "secrets-inherit", "`secrets: inherit` passes every secret; pass only what is needed", lines)
            continue
        if not child(lines, s + 1, e, "timeout-minutes"):
            c.add("WARN", path, s, "no-timeout", f"job `{name}` has no `timeout-minutes` (default is 6 hours)", lines)
        ro = child(lines, s + 1, e, "runs-on")
        if ro:
            runs_on = "\n".join(lines[ro[2]:ro[3]])
            if "self-hosted" in runs_on:
                c.add("ERROR" if pr_like else "WARN", path, ro[2], "self-hosted-runner",
                      "self-hosted runner" + (" on a PR/comment trigger: fork code would run on your machine" if pr_like
                                              else ": only for private repos, ideally ephemeral"), lines)
        is_deploy = s in deploy
        for off, raw in enumerate(body):
            i = s + off
            if re.match(r"^\s*continue-on-error:\s*true\b", raw):
                c.add("ERROR", path, i, "hidden-failure", "`continue-on-error: true` lets a failing step pass", lines)
            if re.search(r"uses:\s*\S*actions/checkout@", raw):
                step_end = i + 1
                while step_end < e and not (is_content(lines[step_end]) and lines[step_end].lstrip().startswith("- ")
                                            and indent(lines[step_end]) <= indent(raw)):
                    step_end += 1
                if "persist-credentials: false" not in "\n".join(lines[i:step_end]).replace("persist-credentials:false", "persist-credentials: false"):
                    c.add("WARN", path, i, "checkout-credentials", "checkout without `persist-credentials: false`", lines)
            if is_deploy and (re.search(r"uses:\s*actions/cache@", raw) or re.search(r"^\s*cache:\s*\S", raw)
                              or "type=gha" in raw):
                c.add("WARN", path, i, "cache-in-release", "cache restored in a deploy/release job (cache poisoning risk)", lines)

    common_rules(c, path, lines, deploy)


# ---------------- GitLab ----------------

GITLAB_RESERVED = {"stages", "variables", "include", "default", "workflow", "image", "services", "cache",
                   "before_script", "after_script", "spec"}
GL_UNTRUSTED = re.compile(r"\$\{?(CI_COMMIT_MESSAGE|CI_COMMIT_TITLE|CI_COMMIT_DESCRIPTION|CI_COMMIT_BRANCH|CI_COMMIT_REF_NAME|"
                          r"CI_MERGE_REQUEST_TITLE|CI_MERGE_REQUEST_DESCRIPTION|CI_MERGE_REQUEST_SOURCE_BRANCH_NAME|"
                          r"CI_COMMIT_TAG_MESSAGE)\b")


def gitlab_include_rules(c, path, lines):
    top = children(lines, 0, len(lines))
    inc = next(((v, i, e) for k, v, i, e in top if k == "include"), None)
    if not inc:
        return
    v, i, e = inc
    if v:
        val = v.strip("'\"")
        if val.startswith("http"):
            c.add("ERROR", path, i, "unpinned-include", f"remote include `{val}` without `integrity:`; vendor it or add integrity", lines)
        return
    for s, end in list_items(lines, i + 1, e):
        f = item_fields(lines, s, end)
        first = lines[s].strip()[1:].strip()
        if not f and first:
            val = first.strip("'\"")
            if val.startswith("http"):
                c.add("ERROR", path, s, "unpinned-include", f"remote include `{val}` without `integrity:`", lines)
            continue
        if "project" in f:
            ref = f.get("ref")
            if not ref:
                c.add("ERROR", path, f["project"][1], "unpinned-include",
                      f"project include `{f['project'][0].strip(chr(39) + chr(34))}` has no `ref:`; it follows the default branch", lines)
            else:
                r = ref[0].strip("'\"")
                if SHA40.match(r):
                    pass
                elif SEMVER.match(r):
                    c.add("WARN", path, ref[1], "include-not-sha", f"include ref `{r}` is a tag; tags can move, prefer the commit SHA", lines)
                else:
                    c.add("ERROR", path, ref[1], "unpinned-include", f"include ref `{r}` is a branch or moving ref; pin a commit SHA", lines)
        if "remote" in f and "integrity" not in f:
            c.add("ERROR", path, f["remote"][1], "unpinned-include", "remote include without `integrity:`; vendor it or add integrity", lines)
        if "component" in f:
            comp = f["component"][0].strip("'\"")
            ver = comp.rsplit("@", 1)[1] if "@" in comp else ""
            if not ver or ver.startswith("~") or ver in ("main", "master", "latest"):
                c.add("ERROR", path, f["component"][1], "unpinned-include", f"component `{comp}` is not pinned to a version or SHA", lines)
            elif not (SHA40.match(ver) or SEMVER.match(ver)):
                if re.fullmatch(r"v?\d+(\.\d+)?", ver):
                    c.add("WARN", path, f["component"][1], "include-not-sha", f"component `{comp}` pinned to a partial version; use x.y.z or a SHA", lines)
                else:
                    c.add("ERROR", path, f["component"][1], "unpinned-include", f"component `{comp}` pinned to a branch", lines)


def gitlab_rules(c: Collector, path: Path, lines, is_main=True):
    text = "\n".join(lines)
    top = children(lines, 0, len(lines))
    jobs = [(k, i, e) for k, v, i, e in top if k not in GITLAB_RESERVED]
    deploy = deploy_line_set(lines, jobs)
    gitlab_include_rules(c, path, lines)
    for i, raw in enumerate(lines):
        code = strip_comment(raw)
        if re.match(r"^\s*allow_failure:\s*true\b", code):
            c.add("ERROR", path, i, "hidden-failure", "`allow_failure: true` lets a failing job pass", lines)
        if re.search(r"\bCI_JOB_JWT(_V2)?\b", code):
            c.add("ERROR", path, i, "deprecated-jwt", "`CI_JOB_JWT` was removed; use `id_tokens:` with an `aud`", lines)
        if GL_UNTRUSTED.search(code) and re.search(r"\beval\b|\b(ba|z)?sh\s+-c\b|\bpython3?\s+-c\b|\bnode\s+-e\b", code):
            c.add("ERROR", path, i, "template-injection", "MR-author-controlled variable passed to eval / -c; quote it and never evaluate it", lines)
    for name, s, e in jobs:
        body = "\n".join(lines[s:e])
        idt = child(lines, s + 1, e, "id_tokens")
        if idt:
            for k2, v2, i2, e2 in children(lines, idt[2] + 1, idt[3]):
                if not child(lines, i2 + 1, e2, "aud"):
                    c.add("ERROR", path, i2, "oidc-audience", f"id token `{k2}` has no `aud`; scope it to one consumer", lines)
        if re.search(r"^\s*environment\s*:", body, re.M):
            if not re.search(r"^\s*resource_group\s*:", body, re.M):
                c.add("WARN", path, s, "deploy-concurrency", f"deploy job `{name}` has no `resource_group:`; two deploys can race", lines)
            cache = child(lines, s + 1, e, "cache")
            if cache and cache[1].strip() != "[]":
                c.add("WARN", path, cache[2], "cache-in-release", f"deploy job `{name}` restores a cache (poisoning risk); use `cache: []`", lines)
        if re.search(r"test|lint|check|scan|audit", name, re.I) and re.search(r"^\s*when:\s*manual\b", body, re.M):
            c.add("WARN", path, s, "manual-gate", f"gate job `{name}` is manual; it will not block merges", lines)
    if is_main and "timeout:" not in text:
        c.add("WARN", path, 0, "no-timeout", "no `timeout:` (set `default: timeout:`); project default is 1 hour", lines)
    common_rules(c, path, lines, deploy)


# ---------------- Bitbucket / CircleCI / Azure / Woodpecker / Jenkins ----------------

def bitbucket_rules(c, path, lines):
    text = "\n".join(lines)
    deploy = set()
    for i, raw in enumerate(lines):
        m = re.match(r"^\s*(?:-\s+)?pipe:\s*['\"]?([^\s'\"#]+)", raw)
        if m and is_content(raw):
            ref = m.group(1)
            st = image_status(ref)
            tag = ref.rsplit(":", 1)[1] if st == "tag" else ""
            if st in ("latest", "none"):
                c.add("ERROR", path, i, "unpinned-pipe", f"pipe `{ref}` has no version", lines)
            elif st == "tag" and not SEMVER.match(tag):
                c.add("WARN", path, i, "unpinned-pipe", f"pipe `{ref}` is pinned to a partial version; use x.y.z or a digest", lines)
        if re.match(r"^\s*deployment:\s*\S", raw):
            j = i
            while j > 0 and not re.match(r"^\s*-\s+step:", lines[j]):
                j -= 1
            deploy.update(range(j, min(len(lines), i + 40)))
    if "max-time" not in text:
        c.add("WARN", path, 0, "no-timeout", "no `max-time` (set `options: max-time:`)", lines)
    common_rules(c, path, lines, deploy)


def circleci_rules(c, path, lines):
    top = children(lines, 0, len(lines))
    orbs = next(((i, e) for k, v, i, e in top if k == "orbs"), None)
    if orbs:
        for k, v, i, e in children(lines, orbs[0] + 1, orbs[1]):
            ref = v.strip("'\"")
            ver = ref.rsplit("@", 1)[1] if "@" in ref else ""
            if not ver or ver == "volatile":
                c.add("ERROR", path, i, "unpinned-orb", f"orb `{ref}` is not pinned", lines)
            elif not SEMVER.match(ver):
                c.add("WARN", path, i, "unpinned-orb", f"orb `{ref}` pinned to a partial version; use x.y.z", lines)
    for i, raw in enumerate(lines):
        if re.match(r"^\s*when:\s*always\b", raw):
            c.add("WARN", path, i, "hidden-failure", "`when: always` keeps going after a failed gate; use it only for reporting steps", lines)
    common_rules(c, path, lines)


def azure_rules(c, path, lines):
    text = "\n".join(lines)
    for i, raw in enumerate(lines):
        code = strip_comment(raw)
        if re.match(r"^\s*continueOnError:\s*true\b", code):
            c.add("ERROR", path, i, "hidden-failure", "`continueOnError: true` lets a failing step pass", lines)
        if re.match(r"^\s*persistCredentials:\s*true\b", code):
            c.add("WARN", path, i, "checkout-credentials", "`persistCredentials: true` leaves the token in .git/config", lines)
        if re.match(r"^\s*condition:\s*always\(\)", code):
            c.add("WARN", path, i, "hidden-failure", "`condition: always()` runs after failures; only for reporting steps", lines)
        if re.match(r"^\s*ref:\s*['\"]?refs/heads/", code):
            c.add("ERROR", path, i, "unpinned-include", "template repository referenced by branch; use a protected tag", lines)
    jobs = len(re.findall(r"^\s*-\s+(job|deployment):", text, re.M))
    if jobs and len(re.findall(r"^\s*timeoutInMinutes:", text, re.M)) < jobs:
        c.add("WARN", path, 0, "no-timeout", "some jobs have no `timeoutInMinutes`", lines)
    common_rules(c, path, lines)


def woodpecker_rules(c, path, lines):
    for i, raw in enumerate(lines):
        if re.match(r"^\s*failure:\s*ignore\b", raw):
            c.add("ERROR", path, i, "hidden-failure", "`failure: ignore` lets a failing step pass", lines)
        if re.match(r"^\s*privileged:\s*true\b", raw):
            c.add("WARN", path, i, "privileged", "privileged step: only for allowlisted plugins, never on PR events", lines)
    common_rules(c, path, lines)


def jenkins_rules(c, path, lines):
    text = "\n".join(lines)
    for i, raw in enumerate(lines):
        code = strip_comment(raw)
        if re.search(r"catchError\s*\([^)]*buildResult\s*:\s*['\"]SUCCESS", code):
            c.add("ERROR", path, i, "hidden-failure", "`catchError(buildResult: 'SUCCESS')` hides a failure", lines)
        if re.search(r"returnStatus\s*:\s*true", code):
            c.add("WARN", path, i, "hidden-failure", "`returnStatus: true`: make sure the status is checked", lines)
        m = re.search(r"@Library\(\s*['\"]([^'\"]+)['\"]", code)
        if m:
            lib = m.group(1)
            ver = lib.split("@", 1)[1] if "@" in lib else ""
            if not ver or ver in ("main", "master", "develop"):
                c.add("ERROR", path, i, "unpinned-library", f"shared library `{lib}` not pinned to a tag or SHA", lines)
        if re.search(r"\bsh\s*\(?\s*(script\s*:\s*)?\"[^\"]*\$\{?(params|env)\.", code):
            c.add("ERROR", path, i, "template-injection", "Groovy interpolates params/env into a double-quoted `sh`; use single quotes and env vars", lines)
        if re.search(r"\bsh\s*\(?\s*\"[^\"]*\$\{?[A-Z_]*(TOKEN|SECRET|PASSWORD|PASS|KEY)\b", code):
            c.add("ERROR", path, i, "secret-interpolation", "secret interpolated by Groovy into a double-quoted `sh`; use single quotes", lines)
    if not re.search(r"\btimeout\s*\(", text):
        c.add("WARN", path, 0, "no-timeout", "no `timeout(...)` in options", lines)
    common_rules(c, path, lines)


RULES = {
    "github-actions": lambda c, p, l: gha_rules(c, p, l),
    "forgejo-gitea": lambda c, p, l: gha_rules(c, p, l, forgejo=True),
    "bitbucket": bitbucket_rules,
    "circleci": circleci_rules,
    "azure": azure_rules,
    "woodpecker": woodpecker_rules,
    "jenkins": jenkins_rules,
}


# ---------------- external tools ----------------

def run(cmd, cwd):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def tool_actionlint(c, root, files, status):
    if not shutil.which("actionlint"):
        status["actionlint"] = "missing"
        return
    code, out, err = run(["actionlint", "-no-color", "-oneline"] + [str(f) for f in files], root)
    if code not in (0, 1):
        status["actionlint"] = "failed"
        return
    status["actionlint"] = "ran"
    for ln in out.splitlines():
        m = re.match(r"^(.+?):(\d+):\d+:\s*(.*?)(?:\s+\[([\w-]+)\])?$", ln)
        if m:
            c.items.append(Finding("ERROR", c.rel(root / m.group(1)), int(m.group(2)), m.group(4) or "actionlint",
                                   m.group(3), "actionlint"))


def tool_zizmor(c, root, notes, status):
    cmd = ["zizmor"] if shutil.which("zizmor") else (["uvx", "zizmor"] if shutil.which("uvx") else None)
    if not cmd:
        status["zizmor"] = "missing"
        return
    online = bool(os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    args = cmd + ["--format", "json", "--no-progress"] + ([] if online else ["--offline"]) + [".github/workflows"]
    if not online:
        notes.append("zizmor ran offline: impostor-commit and known-vulnerable-action checks need GH_TOKEN")
    code, out, err = run(args, root)
    try:
        data = json.loads(out or "[]")
    except ValueError:
        status["zizmor"] = "failed"
        notes.append("zizmor output unreadable: " + (err or out)[-300:])
        return
    status["zizmor"] = "ran"
    for f in data:
        if f.get("ignored"):
            continue
        sev = (f.get("determinations") or {}).get("severity", "")
        level = "ERROR" if sev in ("High", "Medium") else "WARN" if sev == "Low" else None
        if not level:
            continue
        loc = (f.get("locations") or [{}])[0]
        local = loc.get("symbolic", {}).get("key", {}).get("Local", {})
        sym = local.get("verbatim_path") or local.get("given_path", "")
        line = loc.get("concrete", {}).get("location", {}).get("start_point", {}).get("row", 0) + 1
        c.items.append(Finding(level, sym or ".github/workflows", line, f.get("ident", "zizmor"),
                               f.get("desc", ""), "zizmor"))


def tool_poutine(c, root, notes, status, scope):
    if not shutil.which("poutine"):
        status["poutine"] = "missing"
        return
    code, out, err = run(["poutine", "analyze_local", ".", "-f", "json", "-q", "--disable-version-check"], root)
    try:
        data = json.loads(out)
    except ValueError:
        status["poutine"] = "failed"
        notes.append("poutine failed (it needs a git repository): " + (err or out).strip()[-300:])
        return
    status["poutine"] = "ran"
    rules = data.get("rules") or {}
    for f in data.get("findings") or []:
        rid = f.get("rule_id", "poutine")
        lvl = (rules.get(rid) or {}).get("level", "warning")
        level = "ERROR" if lvl == "error" else "WARN" if lvl == "warning" else None
        if not level:
            continue
        meta = f.get("meta") or {}
        if meta.get("path") not in scope:   # poutine scans the whole tree, including test fixtures and vendored code
            continue
        c.items.append(Finding(level, meta.get("path", "?"), int(meta.get("line") or 1), rid,
                               (rules.get(rid) or {}).get("title", rid) + (": " + str(meta.get("details")) if meta.get("details") else ""),
                               "poutine"))


def tool_circleci(c, root, files, notes, status):
    if not shutil.which("circleci"):
        notes.append("circleci CLI not installed: `circleci config validate` skipped (optional)")
        return
    code, out, err = run(["circleci", "config", "validate", str(files[0])], root)
    status["circleci"] = "ran"
    if code != 0:
        c.items.append(Finding("ERROR", c.rel(files[0]), 1, "circleci-validate", (err or out).strip()[-400:], "circleci"))


# ---------------- main ----------------

def audit(root: Path, external=True):
    root = Path(root).resolve()
    platforms = find_pipeline_files(root)
    c = Collector(root)
    notes, status = [], {}
    for plat, files in platforms.items():
        for n, f in enumerate(files):
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            if plat == "gitlab":
                gitlab_rules(c, f, lines, is_main=(n == 0))
            else:
                RULES[plat](c, f, lines)
    if platforms and not has_update_bot(root):
        c.items.append(Finding("WARN", ".", 1, "no-update-bot",
                               "no Dependabot or Renovate config: pinned SHAs and digests will go stale"))
    required = sorted({t for p in platforms for t in REQUIRED_TOOLS.get(p, [])})
    if external:
        if "github-actions" in platforms or "forgejo-gitea" in platforms:
            tool_actionlint(c, root, platforms.get("github-actions", []) + platforms.get("forgejo-gitea", []), status)
        if "github-actions" in platforms:
            tool_zizmor(c, root, notes, status)
        if {"github-actions", "gitlab", "azure"} & set(platforms):
            scope = {c.rel(p) for fs in platforms.values() for p in fs}
            tool_poutine(c, root, notes, status, scope)
        if "circleci" in platforms:
            tool_circleci(c, root, platforms["circleci"], notes, status)
    else:
        notes.append("external tools disabled (--no-external)")
    missing = [t for t in required if status.get(t) != "ran"]
    rules_only = [p for p in platforms if not REQUIRED_TOOLS.get(p)]
    if rules_only:
        notes.append("rules-only coverage (no dedicated scanner exists): " + ", ".join(rules_only))
    errors = sum(1 for f in c.items if f.level == "ERROR")
    warnings = sum(1 for f in c.items if f.level == "WARN")
    allowed = sum(1 for f in c.items if f.level == "ALLOW")
    verdict = "FAIL" if errors else ("INCOMPLETE" if missing else "PASS")
    return {
        "verdict": verdict, "errors": errors, "warnings": warnings, "allowed": allowed,
        "platforms": sorted(platforms), "tools": {k: v for k, v in sorted(status.items())},
        "missing": missing, "notes": notes,
        "findings": [asdict(f) for f in sorted(c.items, key=lambda f: (f.level != "ERROR", f.file, f.line))],
    }


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    root = Path(args[0] if args else ".")
    result = audit(root, external="--no-external" not in argv)
    if not result["platforms"]:
        if "--json" in argv:
            print(json.dumps(result, indent=2))
        else:
            print(f"No pipeline files found under {root.resolve()}")
            print("AUDIT FAIL errors=0 warnings=0 allowed=0 platforms=none tools=none missing=none")
        return 2
    if "--json" in argv:
        print(json.dumps(result, indent=2))
    else:
        for f in result["findings"]:
            print(f"{f['level']:5} {f['file']}:{f['line']}  [{f['source']}:{f['rule']}] {f['message']}")
        for t in result["missing"]:
            print(f"MISSING {t}: {INSTALL_HINT.get(t, 'install it')}")
        for n in result["notes"]:
            print(f"NOTE  {n}")
        print(f"AUDIT {result['verdict']} errors={result['errors']} warnings={result['warnings']} allowed={result['allowed']} "
              f"platforms={','.join(result['platforms'])} "
              f"tools={','.join(f'{k}:{v}' for k, v in result['tools'].items()) or 'none'} "
              f"missing={','.join(result['missing']) or 'none'}")
    return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 3}[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
