"""pin.py rewriting (with fake resolvers, no network) and detect_stack.py output."""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
SPEC = importlib.util.spec_from_file_location("pin", SCRIPTS / "pin.py")
PIN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PIN)

SHA_A = "a" * 40
SHA_B = "b" * 40
DIGEST = "sha256:" + "c" * 64


class FakeResolver:
    def __init__(self):
        self.calls = []

    def action(self, repo, ref):
        self.calls.append(("action", repo, ref))
        return SHA_A, "v4.2.2" if ref == "v4" else ref

    def gitlab(self, host, project, ref):
        self.calls.append(("gitlab", host, project, ref))
        return SHA_B

    def image(self, ref):
        self.calls.append(("image", ref))
        return DIGEST


class PinActions(unittest.TestCase):
    def test_pins_action_and_reusable_workflow_and_keeps_layout(self):
        lines = [
            "    steps:",
            "      - uses: actions/checkout@v4",
            "      - uses: 'org/repo/.github/workflows/ci.yml@main'",
            "      - uses: ./.github/actions/local",
            f"      - uses: actions/setup-node@{SHA_B} # v4.1.0",
        ]
        fake = FakeResolver()
        out, report = PIN.process(lines, fake, {"action"})
        self.assertEqual(out[1], f"      - uses: actions/checkout@{SHA_A} # v4.2.2")
        self.assertEqual(out[2], f"      - uses: 'org/repo/.github/workflows/ci.yml@{SHA_A}' # main")
        self.assertEqual(out[3], lines[3])
        self.assertEqual(out[4], lines[4])
        self.assertEqual(fake.calls, [("action", "actions/checkout", "v4"), ("action", "org/repo", "main")])
        self.assertEqual([s for s, _, _ in report], ["PINNED", "PINNED"])

    def test_non_github_host_is_skipped_with_a_hint(self):
        out, report = PIN.process(["- uses: https://code.forgejo.org/actions/checkout@v4"], FakeResolver(), {"action"})
        self.assertEqual(report[0][0], "SKIP")
        self.assertIn("git ls-remote https://code.forgejo.org/actions/checkout", report[0][2])

    def test_check_mode_reports_without_resolving(self):
        fake = FakeResolver()
        out, report = PIN.process(["- uses: actions/checkout@v4"], fake, {"action"}, check=True)
        self.assertEqual(report[0][0], "UNPINNED")
        self.assertEqual(fake.calls, [])
        self.assertEqual(out, ["- uses: actions/checkout@v4"])


class PinGitLab(unittest.TestCase):
    def test_project_include_ref_is_pinned(self):
        lines = ["include:", "  - project: group/ci", "    ref: v1.2.0", "    file: /a.yml",
                 "  - project: group/other", f"    ref: {SHA_A}", "    file: /b.yml"]
        fake = FakeResolver()
        out, report = PIN.process(lines, fake, {"gl-project"}, gitlab_host="gitlab.example.com")
        self.assertEqual(out[2], f"    ref: {SHA_B} # v1.2.0")
        self.assertEqual(out[5], lines[5])
        self.assertEqual(fake.calls, [("gitlab", "gitlab.example.com", "group/ci", "v1.2.0")])

    def test_component_is_pinned_only_when_asked(self):
        lines = ["include:", "  - component: $CI_SERVER_FQDN/grp/comps/lint@1.4.2"]
        out, _ = PIN.process(lines, FakeResolver(), {"gl-project"}, gitlab_host="gitlab.com")
        self.assertEqual(out, lines)
        fake = FakeResolver()
        out, _ = PIN.process(lines, fake, {"gl-component"}, gitlab_host="gitlab.com")
        self.assertEqual(out[1], f"  - component: $CI_SERVER_FQDN/grp/comps/lint@{SHA_B} # 1.4.2")
        self.assertEqual(fake.calls, [("gitlab", "gitlab.com", "grp/comps", "1.4.2")])


class PinImages(unittest.TestCase):
    def test_tagged_images_get_digests_latest_is_refused(self):
        lines = ["  image: node:22.12-slim", "    container: node:latest", "      - uses: docker://alpine:3.21",
                 f"  image: node:22@{DIGEST}", "  image: $IMAGE"]
        fake = FakeResolver()
        out, report = PIN.process(lines, fake, {"image"})
        self.assertEqual(out[0], f"  image: node:22.12-slim@{DIGEST}")
        self.assertEqual(out[1], lines[1])
        self.assertEqual(out[2], f"      - uses: docker://alpine:3.21@{DIGEST}")
        self.assertEqual(out[3:], lines[3:])
        self.assertIn(("SKIP", 1), [(s, i) for s, i, _ in report])
        self.assertEqual(fake.calls, [("image", "node:22.12-slim"), ("image", "alpine:3.21")])


class Detect(unittest.TestCase):
    def detect(self, name):
        out = subprocess.run([sys.executable, "-I", str(SCRIPTS / "detect_stack.py"), str(HERE / "fixtures" / name)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_monorepo_packages_and_platform(self):
        d = self.detect("monorepo")
        self.assertEqual(d["ci_platforms"], ["gitlab"])
        self.assertTrue(d["monorepo"])
        self.assertEqual(d["root_package"]["package_managers"], {"node": "pnpm"})
        self.assertEqual({p["path"]: p["stacks"] for p in d["packages"]},
                         {"apps/web": ["node"], "services/api": ["go"]})
        web = next(p for p in d["packages"] if p["path"] == "apps/web")
        self.assertEqual(web["frameworks"], ["next"])

    def test_all_platforms_detected(self):
        self.assertEqual(self.detect("other-bad")["ci_platforms"], ["azure", "bitbucket", "circleci", "jenkins", "woodpecker"])
        self.assertEqual(self.detect("forgejo-bad")["ci_platforms"], ["forgejo-gitea"])
        self.assertEqual(self.detect("gitlab-good")["pipeline_files"]["gitlab"], [".gitlab-ci.yml", "ci/deploy.yml"])


if __name__ == "__main__":
    unittest.main()
