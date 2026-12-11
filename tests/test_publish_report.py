from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import publish_report as archive
from report_codec import DATA_TAG


class ArchivePublisherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.report = self.folder / 'passive_recon_report_20261212_0155.html'
        manifest = {"schema": 2, "runs": [{"head": {"generated": "2026-12-12T01:55:00+09:00", "runId": 4}}]}
        self.data = ("<!doctype html>\n" + DATA_TAG + json.dumps(manifest) + "</script>" + "가" * 30).encode()
        self.report.write_bytes(self.data)
        self.env = dict(GITHUB_RUN_NUMBER="4", GITHUB_RUN_ID="444", GITHUB_RUN_ATTEMPT="2",
                        GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
                        GITHUB_REPOSITORY=archive.REPOSITORY, GITHUB_REPOSITORY_ID="5",
                        REPORT_ARCHIVE_TOKEN="fake-test-token")

    def test_chunk_hashes_reconstruct_exact_html_and_utc_time_with_stable_key(self):
        chunks = []
        key = "4-444-2-444-2"

        def send(path, data, headers):
            self.assertEqual(headers["OAI-Sites-Authorization"], "Bearer fake-test-token")
            if path.endswith("/complete"):
                payload = json.loads(data)
                self.assertEqual(path, f"/api/reports/{key}/complete")
                self.assertEqual(payload["bytes"], len(self.data))
                self.assertEqual(payload["generatedAt"], "2026-12-11T16:55:00Z")
                self.assertEqual(payload["parts"], [sha256(chunk).hexdigest() for chunk in chunks])
                return json.dumps(dict(id=key, path="/reports/" + key)).encode()
            self.assertEqual(path, f"/api/reports/{key}/parts/{len(chunks)}")
            self.assertEqual(headers["X-Chunk-Sha256"], sha256(data).hexdigest())
            chunks.append(data)
            return b""

        with patch.object(archive, "CHUNK_BYTES", 40):
            url = archive.publish(self.report, self.env, send)
        self.assertEqual(url, "https://" + archive.HOST + "/reports/" + key)
        self.assertEqual(b"".join(chunks), self.data)

    def test_backfill_preserves_original_run_and_rerun_attempt_at_time_of_report(self):
        source_repo = dict(id=5, full_name=archive.REPOSITORY)
        run = dict(id=444, run_number=4, workflow_id=9, path=".github/workflows/passive_recon.yml",
                   head_branch="main", event="workflow_dispatch", status="completed", conclusion="success",
                   head_sha="a"*40, pull_requests=[], repository=source_repo, head_repository=source_repo)
        data = dict(self.env, GITHUB_RUN_ID="999", GITHUB_RUN_NUMBER="17", GITHUB_RUN_ATTEMPT="3", SOURCE_RUN_ID="444")

        def api(path):
            if path.endswith("workflows/passive_recon.yml"):
                return dict(id=9, path=run["path"])
            if path.endswith("/444"):
                return dict(run, run_attempt=2, run_started_at="2026-12-12T18:00:00Z")
            self.assertTrue(path.endswith("/444/attempts/1"))
            return dict(run, run_attempt=1, run_started_at="2026-12-11T15:49:05Z")

        _, stamp, number = archive.report_metadata(self.report)
        self.assertEqual(archive.report_id(data, stamp, number, api), "4-444-1-999-3")
        with self.assertRaises(ValueError):
            archive.report_id(data, stamp, 17, api)

    def test_cancelled_recovery_uses_original_creation_time_and_marked_id(self):
        _, stamp, number = archive.report_metadata(self.report)
        repo = {"id": 5, "full_name": archive.REPOSITORY}
        original = dict(id=444, run_number=4, run_attempt=1, workflow_id=9,
                        path=".github/workflows/passive_recon.yml", head_branch="main", event="workflow_dispatch",
                        pull_requests=[], status="completed", conclusion="cancelled", head_sha="a" * 40,
                        repository=repo, head_repository=repo, created_at="2026-12-11T16:55:00Z",
                        run_started_at="2026-12-11T16:55:10Z")
        env = dict(self.env, GITHUB_RUN_ID="777", SOURCE_RUN_ID="444", REPORT_ARCHIVE_RECOVERED="true")
        def fetch(path):
            return original if path.endswith("/444") else {"id": 9, "path": original["path"]}
        self.assertEqual(archive.report_id(env, stamp, number, fetch), "4-444-1-777-2-r")
        with self.assertRaises(ValueError):
            archive.report_metadata(self.report, recovered_source="444")

    def test_host_matrix_reports_have_separate_ids(self):
        _, stamp, _ = archive.report_metadata(self.report)
        for index in ("0", "1", "255"):
            self.assertEqual(archive.report_id(dict(self.env, REPORT_ARCHIVE_HOST_INDEX=index), stamp, None),
                             "4-444-2-444-2-h" + index)
        for invalid in ("", "00", "256", "name.example"):
            with self.assertRaises(ValueError):
                archive.report_id(dict(self.env, REPORT_ARCHIVE_HOST_INDEX=invalid), stamp, None)

    def test_direct_and_encrypted_inputs_use_only_one_dashboard(self):
        zipped = self.folder / "saved.zip"
        subprocess.run(["zip", "-q", "-P", "synthetic", str(zipped), self.report.name],
                       cwd=self.folder, check=True)
        with patch.dict(os.environ, {"REPORT_PASSWORD": "synthetic"}):
            with archive.report_file(zipped, True) as path:
                self.assertEqual(path.read_bytes(), self.data)
            self.assertFalse(path.exists())
            other = self.folder / "extra.txt"
            other.write_text("do not upload")
            subprocess.run(["zip", "-q", "-P", "synthetic", str(zipped), other.name],
                           cwd=self.folder, check=True)
            with self.assertRaises(ValueError), archive.report_file(zipped, True):
                pass

    def test_redirect_never_reaches_another_origin_and_retry_reuses_same_chunk(self):
        client = Mock()
        client.getresponse.return_value.status = 307
        opener = Mock(return_value=client)
        with self.assertRaises(archive.ArchiveError):
            archive.post("/fixed", b"data", {}, opener, lambda _: None)
        opener.assert_called_once_with(archive.HOST, timeout=45)
        good = Mock(status=200)
        good.read.return_value = b"ok"
        client.getresponse.side_effect = [Mock(status=503), good]
        self.assertEqual(archive.post("/fixed", b"data", {}, opener, lambda _: None), b"ok")
        self.assertEqual(client.request.call_args_list[-2:], [client.request.call_args] * 2)

    def test_no_token_skips_and_failure_does_not_emit_payload_or_credentials(self):
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()) as out:
            self.assertEqual(archive.main([str(self.report)]), 0)
            self.assertIn("미설정", out.getvalue())
        with patch.dict(os.environ, self.env, clear=True), patch.object(archive, "publish",
                side_effect=ValueError("sensitive-payload")), redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()):
            self.assertEqual(archive.main([str(self.report)]), 1)
            self.assertNotIn("sensitive-payload", out.getvalue())
            self.assertNotIn(self.env["REPORT_ARCHIVE_TOKEN"], out.getvalue())

    def test_reject_wrong_report_and_unconfirmed_response(self):
        with self.assertRaises(archive.ArchiveError):
            archive.publish(self.report, self.env, lambda *args: b'{"id":"other","path":"/login"}')
        with self.assertRaises(ValueError):
            archive.publish(self.report, dict(self.env, GITHUB_RUN_NUMBER="8"), Mock())
        self.report.write_text("<html>other file</html>")
        with self.assertRaises(ValueError):
            archive.publish(self.report, self.env, Mock())
