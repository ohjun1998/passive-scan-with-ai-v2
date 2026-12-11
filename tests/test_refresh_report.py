from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile

import yaml

import refresh_report as refresh
from report_codec import DATA_TAG, script_data
from report_dashboard import read_dashboard, workbook_snapshot
from report_observations import apply_observations
from test_dashboard import sample_workbook


class TrustedArtifactTests(unittest.TestCase):
    def setUp(self):
        self.repo = "owner/report-repo"
        self.workflow = {"path": refresh.WORKFLOW, "id": 42}
        self.run = {"id": 123, "workflow_id": 42, "path": refresh.WORKFLOW, "head_branch": "main",
                    "event": "workflow_dispatch", "pull_requests": [], "status": "completed", "conclusion": "success",
                    "head_sha": "a" * 40, "repository": {"id": 5, "full_name": self.repo},
                    "head_repository": {"id": 5, "full_name": self.repo}}
        self.artifact = {"id": 456, "name": refresh.ARTIFACT, "expired": False, "size_in_bytes": 500,
                         "workflow_run": {"id": 123, "repository_id": 5, "head_repository_id": 5,
                                          "head_branch": "main", "head_sha": "a" * 40}}
        self.listing = {"total_count": 1, "artifacts": [self.artifact]}
        self.routes = []

    def get(self, route):
        self.routes.append(route)
        if route.endswith("workflows/passive_recon.yml"):
            return self.workflow
        if route.endswith("runs/123"):
            return self.run
        return self.listing

    def select(self):
        return refresh.trusted_artifact(self.repo, 5, 123, 999, get=self.get)

    def test_completed_success_or_failure_with_final_artifact(self):
        for outcome in ("success", "failure"):
            self.run["conclusion"] = outcome
            self.assertEqual(self.select(), 456)
        self.assertTrue(all(route.startswith("repos/owner/report-repo/actions/") for route in self.routes))

    def test_rejects_foreign_branch_pr_wrong_workflow_and_own_refresh(self):
        cases = {"path": ".github/workflows/refresh-report.yml", "head_branch": "feature",
                 "event": "pull_request", "pull_requests": [{"number": 1}], "status": "in_progress",
                 "conclusion": "cancelled", "workflow_id": 99, "id": 124,
                 "repository": {"id": 5, "full_name": "other/repo"},
                 "head_repository": {"id": 7, "full_name": self.repo}, "head_sha": "not-a-commit"}
        original = deepcopy(self.run)
        for field, value in cases.items():
            with self.subTest(field=field):
                self.run = {**original, field: value}
                with self.assertRaises(ValueError):
                    self.select()
        self.run = original
        with self.assertRaises(ValueError):
            refresh.trusted_artifact(self.repo, 5, 123, 123, get=self.get)

    def test_requires_unique_unexpired_size_bounded_matching_artifact(self):
        original = deepcopy(self.artifact)
        cases = {"name": "passive-recon-refreshed-123-999-1", "expired": True,
                 "size_in_bytes": refresh.MAX_SOURCE_ARCHIVE + 1,
                 "workflow_run": {**original["workflow_run"], "id": 124}}
        for field, value in cases.items():
            with self.subTest(field=field):
                self.listing["artifacts"] = [{**original, field: value}]
                with self.assertRaises(ValueError):
                    self.select()
        self.listing["artifacts"] = [original, deepcopy(original)]
        with self.assertRaises(ValueError):
            self.select()

    def test_legacy_full_archive_larger_than_one_gib_but_report_output_stays_bounded(self):
        self.artifact["size_in_bytes"] = 1_140_313_241
        self.assertEqual(self.select(), 456)
        self.assertLess(refresh.MAX_OUTPUT_ARCHIVE, self.artifact["size_in_bytes"])

    def test_fetches_only_exact_artifact_name_once_and_rejects_truncated_matches(self):
        self.assertEqual(self.select(), 456)
        self.assertTrue(self.routes[-1].endswith("?name=passive-recon-master-report-secured&per_page=2"))
        self.assertEqual(len(self.routes), 3)
        self.listing["total_count"] = 3
        with self.assertRaises(ValueError):
            self.select()

    def test_numeric_input_only_and_no_error_details(self):
        for value in ("123;echo TOKEN-SENTINEL", "https://example.test/123", "１２３", "0", "123\n", "-1", "01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                refresh.numeric_id(value)
        self.assertEqual(refresh.numeric_id("123"), 123)
        output = StringIO()
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/heads/main"}), \
                redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(refresh.main(["validate"]), 1)
        self.assertNotIn("Traceback", output.getvalue())
        self.assertNotIn("TOKEN-SENTINEL", output.getvalue())


@unittest.skipUnless(shutil.which("zip"), "Info-ZIP is required for encrypted report fixtures")
class RefreshSavedReportTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.password = "PASSWORD-SENTINEL"
        self.source = self.root / "passive_recon_report_20261130_2100.html"
        wb = sample_workbook()
        try:
            self.record = apply_observations([
                workbook_snapshot(wb, generated="2026-11-30T21:00:00+09:00", scope=["docs.example"])
            ])[0]
        finally:
            wb.close()
        # Schema 1 represents an older supported HTML report, with no current template.
        self.record.pop("urlCollection", None)
        self.record["images"] = ["saved.png"]
        self.source.write_text("<!doctype html><p>OLD-VIEWER-SENTINEL</p>" + DATA_TAG +
                               script_data({"schema": 1, "runs": [self.record]}) + "</script>", encoding="utf-8")
        self.archive = self.root / refresh.INNER_ZIP
        self.output = self.root / "new" / "passive_recon_report_refreshed_secured.zip"
        self.encrypt()
        network = patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access"))
        network.start()
        self.addCleanup(network.stop)

    def encrypt(self):
        self.archive.unlink(missing_ok=True)
        subprocess.run(["zip", "-q", "-P", self.password, str(self.archive), self.source.name],
                       cwd=self.root, check=True, capture_output=True, timeout=10)

    def test_refreshes_legacy_html_only_and_keeps_original_archive(self):
        with ZipFile(self.archive, "a") as bundle:
            bundle.writestr("screenshot_report/images/saved.png", b"IMAGE-SENTINEL")
            bundle.writestr("logs/source.log", b"RAW-SOURCE-SENTINEL")
            bundle.writestr("../escape.txt", b"PATH-SENTINEL")
        original = self.archive.read_bytes()
        stdout = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stdout):
            refresh.refresh(self.archive, self.output, self.password)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(self.archive.read_bytes(), original)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        with ZipFile(self.output) as bundle:
            self.assertEqual(bundle.namelist(), [self.source.name])
            self.assertTrue(bundle.infolist()[0].flag_bits & 1)
            with self.assertRaises(RuntimeError):
                bundle.read(self.source.name, pwd=b"wrong")
            rendered = bundle.read(self.source.name, pwd=self.password.encode()).decode()
        self.assertNotIn("OLD-VIEWER-SENTINEL", rendered)
        self.assertIn('id="pageJumpForm"', rendered)
        for sentinel in ("PASSWORD-SENTINEL", "IMAGE-SENTINEL", "RAW-SOURCE-SENTINEL", "PATH-SENTINEL"):
            self.assertNotIn(sentinel, rendered)
        decoded = self.root / "refreshed.html"
        decoded.write_text(rendered, encoding="utf-8")
        result = read_dashboard(decoded)[0]
        self.assertEqual(result["urls"], self.record["urls"])
        self.assertEqual(result["generated"], self.record["generated"])
        self.assertEqual(result["images"], ["saved.png"])
        self.assertFalse((self.root / "escape.txt").exists())
        again = self.root / "again" / "secured.zip"
        refresh.refresh(self.output, again, self.password)
        with ZipFile(again) as bundle:
            decoded.write_bytes(bundle.read(self.source.name, pwd=self.password.encode()))
        self.assertEqual(read_dashboard(decoded)[0], result)

    def test_accepts_actions_wrapper_without_extracting_other_members(self):
        wrapper = self.root / "actions.zip"
        with ZipFile(wrapper, "w") as bundle:
            bundle.write(self.archive, refresh.INNER_ZIP)
            bundle.writestr("unexpected/entry.txt", b"UNUSED-SENTINEL")
        refresh.refresh(wrapper, self.output, self.password)
        self.assertTrue(self.output.is_file())
        self.assertFalse((self.root / "unexpected").exists())

    def test_wrong_password_and_parser_failures_are_atomic_and_quiet(self):
        for password in ("WRONG-PASSWORD-SENTINEL", ""):
            with self.subTest(password=password):
                output = StringIO()
                with patch.dict(os.environ, {"REPORT_PASSWORD": password}), redirect_stdout(output), redirect_stderr(output):
                    self.assertEqual(refresh.main(["refresh", "--input", str(self.archive), "--output", str(self.output)]), 1)
                self.assertFalse(self.output.exists())
                for sentinel in (password or "PASSWORD-SENTINEL", self.source.name, "Traceback"):
                    self.assertNotIn(sentinel, output.getvalue())
                if self.output.parent.exists():
                    self.assertEqual(list(self.output.parent.iterdir()), [])
        self.source.write_text("RAW-SOURCE-SENTINEL", encoding="utf-8")
        self.encrypt()
        output = StringIO()
        with patch.dict(os.environ, {"REPORT_PASSWORD": self.password}), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(refresh.main(["refresh", "--input", str(self.archive), "--output", str(self.output)]), 1)
        self.assertNotIn("RAW-SOURCE-SENTINEL", output.getvalue())
        self.assertNotIn(self.password, output.getvalue())
        self.assertEqual(list(self.output.parent.iterdir()), [])

    def test_rejects_plaintext_duplicate_members_symlinks_and_size_limits(self):
        with patch.object(refresh, "MAX_HTML", 1), self.assertRaises(ValueError):
            refresh.refresh(self.archive, self.output, self.password)
        with patch.object(refresh, "MAX_SOURCE_ARCHIVE", 1), self.assertRaises(ValueError):
            refresh.refresh(self.archive, self.output, self.password)
        with patch.object(refresh, "MAX_MEMBERS", 0), self.assertRaises(ValueError):
            refresh.refresh(self.archive, self.output, self.password)
        link = self.root / "linked.zip"
        link.symlink_to(self.archive)
        with self.assertRaises(ValueError):
            refresh.refresh(link, self.output, self.password)
        with ZipFile(self.archive, "a") as bundle, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            bundle.writestr(self.source.name, "duplicate")
        with self.assertRaises(ValueError):
            refresh.refresh(self.archive, self.output, self.password)
        with ZipFile(self.archive, "w") as bundle:
            bundle.write(self.source, self.source.name)
        with self.assertRaises(ValueError):
            refresh.refresh(self.archive, self.output, self.password)
        self.assertFalse(self.output.exists())

    def test_preserves_existing_output_and_suppresses_subprocess_diagnostics(self):
        self.output.parent.mkdir()
        self.output.write_bytes(b"existing output")
        with self.assertRaises(ValueError):
            refresh.refresh(self.archive, self.output, self.password)
        self.assertEqual(self.output.read_bytes(), b"existing output")
        self.output.unlink()
        output = StringIO()
        failure = subprocess.CalledProcessError(1, ["zip", "-P", self.password], stderr=b"RAW-SOURCE-SENTINEL")
        with patch("refresh_report.subprocess.run", side_effect=failure), \
                patch.dict(os.environ, {"REPORT_PASSWORD": self.password}), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(refresh.main(["refresh", "--input", str(self.archive), "--output", str(self.output)]), 1)
        self.assertNotIn(self.password, output.getvalue())
        self.assertNotIn("RAW-SOURCE-SENTINEL", output.getvalue())
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.output.parent.iterdir()), [])


class RefreshWorkflowTests(unittest.TestCase):
    def test_manual_read_only_trusted_workflow_uploads_only_new_encrypted_zip(self):
        source = Path(".github/workflows/refresh-report.yml").read_text(encoding="utf-8")
        document = yaml.safe_load(source)
        triggers = document.get("on", document.get(True))
        self.assertEqual(set(triggers), {"workflow_dispatch"})
        self.assertEqual(set(triggers["workflow_dispatch"]["inputs"]), {"run_id", "verify_checkpoints"})
        self.assertFalse(triggers["workflow_dispatch"]["inputs"]["verify_checkpoints"]["default"])
        self.assertEqual(document["permissions"], {"contents": "read", "actions": "read"})
        job = document["jobs"]["refresh"]
        self.assertIn("github.ref == 'refs/heads/main'", job["if"])
        self.assertEqual(job["timeout-minutes"], 20)
        steps = job["steps"]
        for step in steps:
            if "uses" in step:
                self.assertRegex(step["uses"], r"^actions/[a-z-]+@[0-9a-f]{40}$")
        checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
        self.assertFalse(checkout["with"]["persist-credentials"])
        secret_steps = [step for step in steps if "ACTIONS_CRYPTO_PASSWORD" in str(step)]
        self.assertEqual(len(secret_steps), 3)
        self.assertIn("refresh_report.py refresh", secret_steps[0]["run"])
        self.assertIn("publish_report.py --encrypted", secret_steps[2]["run"])
        verify = secret_steps[1]
        self.assertEqual(verify["if"], "inputs.verify_checkpoints")
        self.assertIn("verify_capture_checkpoints.py", verify["run"])
        checkpoint = next(s for s in steps if s.get("with", {}).get("pattern") == "screenshot-checkpoint-*")
        self.assertFalse(checkpoint["with"]["merge-multiple"])
        self.assertEqual(checkpoint["with"]["run-id"], "${{ steps.source.outputs.run_id }}")
        upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@"))
        self.assertEqual(upload["with"]["path"], "${{ runner.temp }}/passive-report-refresh-output/passive_recon_report_refreshed_secured.zip")
        self.assertLess(steps.index(upload), steps.index(checkpoint))
        self.assertLess(steps.index(checkpoint), steps.index(verify))
        self.assertFalse(upload["with"]["overwrite"])
        self.assertTrue(upload["with"]["name"].startswith("passive-recon-refreshed-"))
        summary = next(step for step in steps if "GITHUB_STEP_SUMMARY" in step.get("run", ""))
        self.assertEqual(summary["env"]["SOURCE_RUN_ID"], "${{ steps.source.outputs.run_id }}")
        self.assertEqual(summary["env"]["REFRESHED_ARTIFACT_URL"], "${{ steps.refreshed.outputs.artifact-url }}")
        self.assertNotIn("TARGET_DOMAINS", source)
        self.assertNotIn("workflow_call", source)
