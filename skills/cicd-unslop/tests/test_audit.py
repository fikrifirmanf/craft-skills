"""Audit rules: every bad fixture must fail with the named rules; every good fixture must have zero errors.

Runs with external tools disabled so results do not depend on what is installed.
"""
import contextlib
import importlib.util
import io
import shutil
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
SPEC = importlib.util.spec_from_file_location("audit_ci", HERE.parent / "scripts" / "audit_ci.py")
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def run(name):
    return AUDIT.audit(FIX / name, external=False)


def rules_at(result, level):
    return {(f["file"], f["line"], f["rule"]) for f in result["findings"] if f["level"] == level}


def rule_names(result, level):
    return {f["rule"] for f in result["findings"] if f["level"] == level}


class GitHubActions(unittest.TestCase):
    def test_bad_workflow_reports_each_problem_on_its_line(self):
        r = run("gha-bad")
        self.assertEqual(r["verdict"], "FAIL")
        f = ".github/workflows/ci.yml"
        expected_errors = {
            (f, 1, "permissions"),
            (f, 2, "dangerous-trigger"),         # pull_request_target + head checkout
            (f, 9, "self-hosted-runner"),        # self-hosted on PR trigger
            (f, 11, "unpinned-action"),
            (f, 15, "hidden-failure"),           # npm test || true
            (f, 16, "skipped-tests"),            # --passWithNoTests
            (f, 17, "hidden-failure"),           # continue-on-error: true
            (f, 19, "template-injection"),       # run: block
            (f, 23, "template-injection"),       # github-script script:
            (f, 24, "unpinned-image"),           # docker://alpine:latest
            (f, 25, "ssh-no-hostkey"),
            (f, 27, "debug-trace"),
            (f, 29, "unpinned-action"),          # reusable workflow @main
        }
        self.assertEqual(rules_at(r, "ERROR"), expected_errors)
        self.assertEqual(rule_names(r, "WARN"), {
            "no-update-bot", "comment-trigger", "required-check-paths", "no-timeout",
            "checkout-credentials", "unfrozen-install", "secrets-inherit"})

    def test_good_workflows_have_no_errors_or_warnings(self):
        r = run("gha-good")
        self.assertEqual(r["errors"], 0, r["findings"])
        self.assertEqual(r["warnings"], 0, r["findings"])

    def test_allow_marker_with_reason_downgrades_to_allow(self):
        r = run("gha-good")
        allowed = [f for f in r["findings"] if f["level"] == "ALLOW"]
        self.assertEqual(len(allowed), 1)
        self.assertEqual(allowed[0]["rule"], "hidden-failure")
        self.assertIn("report-only job", allowed[0]["message"])

    def test_allow_marker_without_reason_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "x.yml").write_text(
                "on: push\npermissions: {}\njobs:\n  a:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
                "    steps:\n      - run: npm test || true  # cicd-unslop: allow\n")
            r = AUDIT.audit(Path(d), external=False)
        errs = [f for f in r["findings"] if f["rule"] == "hidden-failure"]
        self.assertEqual(errs[0]["level"], "ERROR")
        self.assertIn("give a reason", errs[0]["message"])

    def test_job_level_permissions_without_top_level_is_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "x.yml").write_text(
                "on: workflow_call\njobs:\n  a:\n    permissions: { contents: read }\n    runs-on: ubuntu-latest\n"
                "    timeout-minutes: 5\n    steps:\n      - run: echo hi\n")
            r = AUDIT.audit(Path(d), external=False)
        self.assertNotIn("permissions", rule_names(r, "ERROR"))

    def test_self_hosted_without_pr_trigger_is_a_warning_not_error(self):
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "x.yml").write_text(
                "on: push\npermissions: {}\njobs:\n  a:\n    runs-on: [self-hosted, linux]\n    timeout-minutes: 5\n"
                "    steps:\n      - run: echo hi\n")
            r = AUDIT.audit(Path(d), external=False)
        self.assertIn("self-hosted-runner", rule_names(r, "WARN"))
        self.assertNotIn("self-hosted-runner", rule_names(r, "ERROR"))

    def test_hidden_failure_on_non_gate_command_is_only_a_warning(self):
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "x.yml").write_text(
                "on: push\npermissions: {}\njobs:\n  a:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
                "    steps:\n      - run: rm -rf tmp || true\n")
            r = AUDIT.audit(Path(d), external=False)
        self.assertIn("hidden-failure", rule_names(r, "WARN"))
        self.assertEqual(r["errors"], 0)


class GitLab(unittest.TestCase):
    def test_bad_pipeline(self):
        r = run("gitlab-bad")
        self.assertEqual(r["verdict"], "FAIL")
        f = ".gitlab-ci.yml"
        self.assertEqual(rules_at(r, "ERROR"), {
            (f, 2, "unpinned-include"),     # project without ref
            (f, 5, "unpinned-include"),     # ref: main
            (f, 7, "unpinned-include"),     # remote without integrity
            (f, 8, "unpinned-include"),     # component @~latest
            (f, 10, "debug-trace"),
            (f, 12, "unpinned-image"),      # node:latest
            (f, 15, "template-injection"),  # eval "$CI_MERGE_REQUEST_TITLE"
            (f, 16, "hidden-failure"),      # || true
            (f, 17, "hidden-failure"),      # allow_failure: true
            (f, 19, "unpinned-image"),      # node (no tag)
            (f, 30, "oidc-audience"),
            (f, 33, "deprecated-jwt"),
        })
        self.assertEqual(rule_names(r, "WARN"), {
            "no-update-bot", "no-timeout", "manual-gate", "unfrozen-install",
            "deploy-concurrency", "image-not-digest", "cache-in-release"})

    def test_good_pipeline_including_local_include(self):
        r = run("gitlab-good")
        self.assertEqual(r["errors"], 0, r["findings"])
        self.assertEqual(r["warnings"], 0, r["findings"])
        self.assertEqual(r["allowed"], 1)

    def test_quoted_untrusted_variable_without_eval_is_fine(self):
        r = run("gitlab-good")
        self.assertNotIn("template-injection", rule_names(r, "ERROR"))


class OtherPlatforms(unittest.TestCase):
    def test_bad_files_fail_on_each_platform(self):
        r = run("other-bad")
        errors = rules_at(r, "ERROR")
        expected = {
            (".circleci/config.yml", 3, "unpinned-orb"),
            (".circleci/config.yml", 8, "unpinned-image"),
            (".woodpecker.yml", 3, "unpinned-image"),
            (".woodpecker.yml", 5, "hidden-failure"),
            ("Jenkinsfile", 1, "unpinned-library"),
            ("Jenkinsfile", 3, "unpinned-image"),
            ("Jenkinsfile", 7, "hidden-failure"),
            ("Jenkinsfile", 8, "template-injection"),
            ("Jenkinsfile", 11, "secret-interpolation"),
            ("azure-pipelines.yml", 6, "unpinned-include"),
            ("azure-pipelines.yml", 13, "hidden-failure"),
            ("bitbucket-pipelines.yml", 4, "unpinned-image"),
            ("bitbucket-pipelines.yml", 6, "hidden-failure"),
            ("bitbucket-pipelines.yml", 7, "unpinned-pipe"),
        }
        self.assertEqual(errors, expected)
        self.assertEqual(sorted(r["platforms"]), ["azure", "bitbucket", "circleci", "jenkins", "woodpecker"])

    def test_good_files_are_clean(self):
        r = run("other-good")
        self.assertEqual(r["errors"], 0, r["findings"])
        self.assertEqual(r["warnings"], 0, r["findings"])

    def test_forgejo_full_url_actions_are_checked(self):
        r = run("forgejo-bad")
        f = ".forgejo/workflows/ci.yml"
        self.assertTrue({(f, 6, "unpinned-action"), (f, 7, "template-injection"), (f, 1, "permissions")} <= rules_at(r, "ERROR"))
        self.assertIn((f, 6, "checkout-credentials"), rules_at(r, "WARN"))


class Verdicts(unittest.TestCase):
    def test_clean_rules_but_missing_required_tools_is_incomplete_not_pass(self):
        r = run("gha-good")  # external tools disabled, so required tools count as not run
        self.assertEqual(r["verdict"], "INCOMPLETE")
        self.assertEqual(r["missing"], ["actionlint", "zizmor"])

    def test_rules_only_platforms_without_required_tools_can_pass(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(FIX / "other-good" / "Jenkinsfile", Path(d) / "Jenkinsfile")
            (Path(d) / "renovate.json").write_text("{}")
            r = AUDIT.audit(Path(d), external=False)
        self.assertEqual(r["verdict"], "PASS")
        self.assertTrue(any("rules-only" in n for n in r["notes"]))

    def test_cli_exit_codes_and_summary_line(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(AUDIT.main([str(FIX / "gha-bad"), "--no-external"]), 1)
            self.assertEqual(AUDIT.main([str(FIX / "gha-good"), "--no-external"]), 3)
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(AUDIT.main([d, "--no-external"]), 2)
        summaries = [l for l in buf.getvalue().splitlines() if l.startswith("AUDIT ")]
        self.assertTrue(summaries[0].startswith("AUDIT FAIL errors=13 "))
        self.assertTrue(summaries[1].startswith("AUDIT INCOMPLETE errors=0 "))


if __name__ == "__main__":
    unittest.main()
