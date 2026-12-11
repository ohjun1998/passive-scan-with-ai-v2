"""Check local batch accounting and checkpoint publication without visiting a URL."""

import contextlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml

from report_dashboard import generate_dashboard, read_dashboard, write_dashboard
from report_screenshots import read_capture_progress
from screenshot_progress import finish, observation_path, read_targets, watch
from test_dashboard import sample_workbook


class ScreenshotProgressTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = self.root / "capture.sqlite"
        self.output = self.root / "output"
        self.urls = ["https://example.invalid/" + name for name in ("one", "two", "three", "four")]
        self.targets = self.root / "targets.txt"
        self.targets.write_text("\n".join(self.urls + self.urls[:1]) + "\n\n", encoding="utf-8")

    def record(self, rows):
        with sqlite3.connect(self.database) as connection:
            connection.execute("CREATE TABLE results (url TEXT, filename TEXT, failed INTEGER)")
            connection.executemany("INSERT INTO results VALUES (?, ?, ?)", rows)

    def finish(self, code):
        with contextlib.redirect_stdout(StringIO()) as stdout:
            result = finish("00", read_targets(self.targets), self.database, self.output, code, 62)
        self.assertEqual(result, json.loads((self.output / "screenshot_progress_00.json").read_text()))
        self.assertNotIn("example.invalid", stdout.getvalue())
        self.assertNotIn("example.invalid", json.dumps(result))
        self.assertEqual(sum(result[key] for key in ("captured", "failed", "unconfirmed", "unrecorded")), result["assigned"])
        return result

    def test_deduplicates_shard_inputs_and_prefers_explicit_success_over_other_rows(self):
        first, second, third, fourth = self.urls
        self.record([(first, "", 1), (first, "screenshots/a.png", 0), (first, "", 1),
                     (second, "", 1), (second, "", 0), (third, "", 0),
                     ("https://other.invalid/", "other.png", 0)])
        result = self.finish(124)
        self.assertEqual(result, dict(schema=1, group="00", assigned=4, captured=1, failed=1,
                                      unconfirmed=1, unrecorded=1, retried=0, elapsed_seconds=62,
                                      batch_status="timed_out", database_status="available"))
        self.assertEqual((self.output / "missing_urls_00.txt").read_text().splitlines(), [second, third, fourth])

    def test_unique_default_port_alias_can_match_without_conflating_other_inputs(self):
        self.targets.write_text("https://example.invalid\nhttps://example.invalid/a?x=1\nhttps://example.invalid/a?x=2\n")
        self.record([("https://example.invalid:443/", "root.png", 0),
                     ("https://example.invalid:443/a?x=2", "second.png", 0)])
        result = self.finish(0)
        self.assertEqual((result["captured"], result["unrecorded"]), (2, 1))
        self.assertEqual((self.output / "missing_urls_00.txt").read_text().splitlines(), ["https://example.invalid/a?x=1"])
        self.targets.write_text("https://example.invalid\nhttps://example.invalid/\n")
        result = self.finish(0)
        self.assertEqual((result["captured"], result["unrecorded"]), (0, 2))

    def test_no_success_preserves_missing_urls(self):
        self.record([(self.urls[0], "", 1)])
        result = self.finish(0)
        self.assertEqual((result["failed"], result["unrecorded"], result["batch_status"]), (1, 3, "completed"))
        self.assertEqual((self.output / "missing_urls_00.txt").read_text().splitlines(), self.urls)

    def test_empty_input_and_missing_database_are_distinct_from_timeout(self):
        self.targets.write_text("")
        result = self.finish(0)
        self.assertEqual((result["assigned"], result["database_status"], result["batch_status"]), (0, "missing", "empty"))
        self.assertEqual((self.output / "screenshot_manifest_00.json").read_text(), "{}")

    def test_unreadable_database_retains_an_uncertain_result_for_every_target(self):
        self.database.write_text("invalid database")
        result = self.finish(1)
        self.assertEqual((result["unrecorded"], result["database_status"], result["batch_status"]), (4, "unavailable", "error"))
        self.assertEqual((self.output / "screenshot_manifest_00.json").read_text(), "{}")

    def sample_once(self):
        with patch("screenshot_progress.time.sleep", side_effect=InterruptedError), \
                contextlib.redirect_stdout(StringIO()), self.assertRaises(InterruptedError):
            watch("00", read_targets(self.targets), self.database)

    def test_last_available_observation_survives_unreadable_final_db_and_html_reissue(self):
        self.record([(self.urls[0], "001.png", 0), (self.urls[1], "", 1), (self.urls[2], "", 0)])
        def interrupt(iteration):
            if iteration == 0:
                self.database.write_bytes(b"unreadable database")
            else:
                raise InterruptedError
        iterations = iter(range(2))
        with patch("screenshot_progress.time.sleep", side_effect=lambda _: interrupt(next(iterations))), \
                contextlib.redirect_stdout(StringIO()), self.assertRaises(InterruptedError):
            watch("00", read_targets(self.targets), self.database)
        saved = self.finish(124)
        self.assertEqual((saved["database_status"], saved["captured"], saved["unrecorded"]), ("unavailable", 0, 4))
        previous = saved["last_observation"]
        self.assertRegex(previous["observed_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual([previous[k] for k in ("captured", "failed", "unconfirmed", "unrecorded")], [1, 1, 1, 1])
        self.assertNotIn("target_digest", json.dumps(saved))
        self.assertNotIn("example.invalid", observation_path(self.database, "00").read_text())
        # Reopening an existing encrypted report uses the same snapshot sanitizer.
        workbook = sample_workbook()
        self.addCleanup(workbook.close)
        report = self.root / "report.html"
        with patch.dict(os.environ, {"REPORT_SCREENSHOT_PHASE": "", "REPORT_SCREENSHOT_PROGRESS_DIR": str(self.output)}):
            generate_dashboard(workbook, report, ["docs.example"], [], self.root / "previous",
                               execution_options={"mode": "full", "screenshots": True})
        runs = read_dashboard(report)
        self.assertEqual(runs[0]["screenshotProgress"]["groups"][0]["last_observation"], previous)
        write_dashboard(report, runs)
        self.assertEqual(read_dashboard(report)[0]["screenshotProgress"]["groups"][0]["last_observation"], previous)

    def test_snapshot_identity_and_time_bind_it_to_one_assignment(self):
        self.record([(self.urls[0], "early.png", 0)])
        self.sample_once()
        path = observation_path(self.database, "00")
        saved = json.loads(path.read_text())
        self.database.unlink()
        for field, value in [("run", "another-run"), ("attempt", "another-attempt"), ("group", "19")]:
            with self.subTest(field=field):
                path.write_text(json.dumps({**saved, "key": {**saved["key"], field: value}}))
                self.assertNotIn("last_observation", self.finish(1))
        for stamp in ("2000-01-01T00:00:00Z", "2099-01-01T00:00:00Z", "bad timestamp"):
            with self.subTest(stamp=stamp):
                path.write_text(json.dumps({**saved, "observation": {**saved["observation"], "observed_at": stamp}}))
                self.assertNotIn("last_observation", self.finish(1))
        path.write_text(json.dumps(saved))
        self.targets.write_text("\n".join(reversed(self.urls)))
        self.assertEqual(self.finish(1)["last_observation"]["captured"], 1)
        self.targets.write_text("\n".join(self.urls[:-1] + ["https://example.invalid/replacement"]))
        self.assertNotIn("last_observation", self.finish(1))

    def test_final_readable_db_supersedes_previous_and_invalid_prior_cannot_hide_current_summary(self):
        self.record([(self.urls[0], "early.png", 0)])
        self.sample_once()
        self.assertNotIn("last_observation", self.finish(0))
        self.database.unlink()
        summary = self.finish(1)
        path = self.output / "screenshot_progress_00.json"
        previous = summary["last_observation"]
        for overrides in ({"captured": True}, {"captured": -1}, {"unrecorded": 4}, {"observed_at": "2024-02-31T00:00:00Z"}):
            with self.subTest(overrides=overrides):
                path.write_text(json.dumps({**summary, "last_observation": {**previous, **overrides}}))
                row, = read_capture_progress(self.output)["groups"]
                self.assertEqual(row["unrecorded"], 4)
                self.assertNotIn("last_observation", row)

    def test_capture_job_has_one_batch_call_and_an_independent_encrypted_checkpoint(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/passive_recon.yml").read_text()
        job = workflow.split("\n  screenshot-strike:", 1)[1].split("\n  excel-reporter:", 1)[0]
        self.assertEqual(job.count("gowitness scan "), 1)
        self.assertIn("timeout 10m gowitness scan file", job)
        self.assertNotIn("gowitness scan single", job)
        self.assertLess(job.index("name: screenshot-checkpoint-"), job.index("name: strike-results-"))
        self.assertIn('checkpoint/screenshot_checkpoint_${{ matrix.group }}.tar.gz.gpg', job)
        self.assertIn('strike_out "screenshot_manifest_${GROUP}.json" "screenshot_progress_${GROUP}.json" screenshots', job)

    @unittest.skipUnless(shutil.which("gpg") and shutil.which("bash"), "GnuPG and Bash required")
    def test_checkpoint_step_encrypts_images_and_coverage_independently_of_final_artifact(self):
        home = self.root / "gnupg"
        home.mkdir(mode=0o700)
        env = dict(os.environ, GROUP="00", GNUPGHOME=str(home), REPORT_PASSWORD="synthetic-test-password")
        if not os.getenv("GITHUB_ACTIONS"):
            # Fix the fixture's S2K iteration count so GnuPG can run without an agent socket.
            (home / "gpg.conf").write_text("s2k-count 65011712\nno-symkey-cache\nno-autostart\npinentry-mode loopback\n")
        self.output = self.root / "strike_out"
        self.record([(self.urls[0], "saved.png", 0)])
        summary = self.finish(124)
        images = self.output / "screenshots"
        images.mkdir()
        (images / "saved.png").write_bytes(b"offline-fixture-pixels")
        workflow_path = Path(__file__).resolve().parents[1] / ".github/workflows/passive_recon.yml"
        steps = yaml.safe_load(workflow_path.read_text())["jobs"]["screenshot-strike"]["steps"]
        script = next(step["run"] for step in steps if step.get("id") == "checkpoint")
        subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=self.root, env=env, check=True,
                       capture_output=True, timeout=30)
        encrypted = self.root / "checkpoint" / "screenshot_checkpoint_00.tar.gz.gpg"
        data = subprocess.check_output(["gpg", "--batch", "--passphrase", env["REPORT_PASSWORD"], "--decrypt",
                                        str(encrypted)], env=env, stderr=subprocess.DEVNULL, timeout=30)
        with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
            self.assertEqual(json.load(archive.extractfile("screenshot_progress_00.json")), summary)
            self.assertEqual(archive.extractfile("screenshots/saved.png").read(), b"offline-fixture-pixels")
            self.assertEqual(json.load(archive.extractfile("screenshot_manifest_00.json")), {"saved.png": self.urls[0]})
        self.assertFalse((self.root / "encrypted_strike").exists())
