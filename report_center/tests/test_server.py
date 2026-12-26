"""Loopback HTTP and export regression tests. No model server is required."""
from http.client import HTTPConnection
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from report_center import narration


def load_center():
    path = Path(__file__).resolve().parents[1] / "__main__.py"
    spec = importlib.util.spec_from_file_location("report_center.__main__", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"narration": narration}):
        spec.loader.exec_module(module)
    return module


center = load_center()
FACTS = dict(total=12, unique=10, duplicates=2, recorded=9, style="brief")


def sample_document(token=""):
    return f"<html>보고서 {token}</html>".encode()


class ServerTest(unittest.TestCase):
    def setUp(self):
        with patch.object(center, "document", sample_document):
            self.server = center.Center(0)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            if data is None:
                conn.request("GET", path)
            else:
                headers = {"Origin": self.server.origin, "X-Report-Center": self.server.token,
                           "Content-Type": "application/json"}
                conn.request("POST", path, json.dumps(data).encode(), headers)
            with conn.getresponse() as reply:
                return reply.status, reply.headers.get_content_type(), reply.read()
        finally:
            conn.close()

    def test_home_and_explicit_status(self):
        model = {"model": "local-test", "connected": True}
        with patch.object(narration, "status", return_value=model) as status:
            self.assertEqual(self.request("/"), (200, "text/html", sample_document(self.server.token)))
            status.assert_not_called()
            code, mime, body = self.request("/status", {})
            self.assertEqual((code, mime, json.loads(body)), (200, "application/json", model))
            status.assert_called_once_with()

    def test_summary_stream(self):
        packets = [{"text": "고유 항목 "}, {"text": "10건"}, {"inputTokens": 12, "outputTokens": 5}]
        with patch.object(narration, "explain", return_value=iter(packets)) as explain:
            code, mime, body = self.request("/explain", dict(FACTS, job="one"))
            self.assertEqual((code, mime), (200, "application/x-ndjson"))
            self.assertEqual(explain.call_args.args[0], FACTS)
            self.assertEqual([json.loads(line) for line in body.splitlines()],
                             packets + [{"done": True, "cancelled": False}])
        self.assertFalse(self.server.jobs)

    def test_model_failure_releases_job(self):
        with patch.object(narration, "explain", side_effect=RuntimeError("연결을 확인해 주세요.")):
            code, _, body = self.request("/explain", dict(FACTS, job="failed"))
            self.assertEqual((code, json.loads(body)), (200, {"error": "연결을 확인해 주세요."}))
        self.assertFalse(self.server.jobs)

    def test_busy_then_cancel(self):
        ready = threading.Event()
        responses = []

        def wait_for_cancel(facts, cancel):
            ready.set()
            cancel.wait(2)
            return iter(())

        def first_request():
            responses.append(self.request("/explain", dict(FACTS, job="pending")))

        with patch.object(narration, "explain", side_effect=wait_for_cancel) as explain:
            worker = threading.Thread(target=first_request, daemon=True)
            worker.start()
            try:
                self.assertTrue(ready.wait(1))
                self.assertEqual(self.request("/explain", dict(FACTS, job="second"))[0], 409)
                code, _, body = self.request("/cancel", {"job": "pending"})
                self.assertEqual((code, json.loads(body)), (200, {"ok": True}))
            finally:
                worker.join(3)
            explain.assert_called_once()
        [(code, _, body)] = responses
        self.assertEqual((code, json.loads(body)), (200, {"done": True, "cancelled": True}))
        self.assertFalse(self.server.jobs)


class ExportTest(unittest.TestCase):
    def test_standalone_without_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "summary.html"
            with patch.object(sys, "argv", ["report_center", "--export", str(dest)]), \
                    patch.object(center, "document", sample_document):
                center.main()
                self.assertEqual(dest.read_bytes(), sample_document())
                dest.write_bytes(b"existing document")
                with patch.object(sys, "stderr", io.StringIO()), self.assertRaises(SystemExit) as error:
                    center.main()
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(dest.read_bytes(), b"existing document")

    def test_committed_viewer_is_current_and_contains_no_server_session(self):
        viewer = center.document()
        self.assertEqual(viewer, (center.ROOT / "Report_Center_v3.html").read_bytes())
        self.assertIn(b'<meta name="session" content="">', viewer)
        self.assertNotIn(b"/* layout.js */", viewer)
