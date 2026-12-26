import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from report_center import narration


FACTS = dict(total=12, unique=10, duplicates=2, recorded=9, style="brief")
MANAGEMENT = dict(style="management", total=12, closed=9, overdue=3, unassigned=2,
                  awaiting=1, highOpen=3, reopened=5, assessed=8, passed=7)


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, req))
        if self.server.mode == "stall":
            self.server.entered.set()
            self.server.release.wait(3)
            return
        if self.server.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "/other")
            self.end_headers()
            return
        if self.server.mode == "fallback" and req["stream"]:
            self.send_error(422)
            return
        self.send_response(200)
        if self.server.mode == "stream":
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            for text in ("문서 ", "요약"):
                data = {"choices": [{"delta": {"content": text}}]}
                self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")
            self.wfile.write(b'data: {"usage":{"prompt_tokens":17,"completion_tokens":3}}\n\n')
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": "요약"}}]}).encode())


class NarrationTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        self.server.mode = "stream"
        self.server.calls = []
        self.server.entered = threading.Event()
        self.server.release = threading.Event()
        thread = threading.Thread(target=self.server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.release.set)
        env = patch.dict(os.environ, {
            "LOCAL_LLM_BASE": f"http://localhost:{self.server.server_port}/v1/",
            "LOCAL_LLM_MODEL": "local-model",
        })
        env.start()
        self.addCleanup(env.stop)
        self.cancel = threading.Event()

    def test_stream_usage_and_status(self):
        self.assertEqual(narration.status(), {"connected": True, "model": "local-model"})
        self.assertEqual(list(narration.explain(FACTS, self.cancel)),
                         [{"text": "문서 "}, {"text": "요약"}, {"inputTokens": 17, "outputTokens": 3}])
        [(path, payload)] = self.server.calls
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(json.loads(payload["messages"][1]["content"]), FACTS)

    def test_non_stream_fallback(self):
        self.server.mode = "fallback"
        facts = {**FACTS, "recorded": None, "style": "quality"}
        self.assertEqual(list(narration.explain(facts, self.cancel)), [{"text": "요약"}])
        self.assertEqual([body["stream"] for _, body in self.server.calls], [True, False])

    def test_management_uses_only_counts_and_allows_overlapping_groups(self):
        empty = dict.fromkeys(MANAGEMENT, 0)
        empty["style"] = "management"
        upper = dict(MANAGEMENT, total=1_000_000, reopened=1_000_000, assessed=1_000_000,
                     passed=1_000_000)
        for facts in (empty, MANAGEMENT, upper):
            with self.subTest(facts=facts):
                parts = list(narration.explain(facts, self.cancel))
                self.assertEqual(parts[-1], {"inputTokens": 17, "outputTokens": 3})
                _, payload = self.server.calls[-1]
                self.assertEqual(payload["model"], "local-model")
                instructions, user = payload["messages"]
                self.assertIn("경영진", instructions["content"])
                self.assertEqual(json.loads(user["content"]), facts)
        self.assertEqual(len(self.server.calls), 3)

    def test_management_rejects_invalid_metrics_before_model_call(self):
        for change in ({"notes": "extra text"}, {"total": 1_000_001}, {"passed": -1},
                       {"assessed": True}, {"closed": None}, {"overdue": 1.0}, {"total": "12"},
                       {"closed": 13}, {"overdue": 4}, {"unassigned": 4}, {"awaiting": 4},
                       {"highOpen": 4}, {"reopened": 13}, {"passed": 9}, {"style": "brief"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                list(narration.explain({**MANAGEMENT, **change}, self.cancel))
        for field in MANAGEMENT:
            partial = MANAGEMENT.copy()
            del partial[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                list(narration.explain(partial, self.cancel))
        self.assertFalse(self.server.calls)

    def test_interrupt_before_first_token(self):
        self.server.mode = "stall"
        result = []
        def work():
            result.append(list(narration.explain(FACTS, self.cancel)))

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.assertTrue(self.server.entered.wait(1))
        self.cancel.set()
        thread.join(1)
        self.assertEqual(result, [[]])

    def test_input_validation(self):
        for change in ({"notes": ""}, {"total": True}, {"total": 13}, {"recorded": 11},
                       {"total": -1}, {"style": "other"}, {"duplicates": 7, "unique": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                list(narration.explain({**FACTS, **change}, self.cancel))
        self.assertFalse(self.server.calls)

    def test_address_and_redirect_restrictions(self):
        self.server.mode = "redirect"
        with self.assertRaises(RuntimeError):
            list(narration.explain(FACTS, self.cancel))
        self.assertEqual(len(self.server.calls), 1)
        for base in ("http://example.org", "http://127.0.0.1:0", "http://user@localhost"):
            with self.subTest(base=base), patch.dict(os.environ, LOCAL_LLM_BASE=base):
                with self.assertRaises(ValueError):
                    list(narration.explain(FACTS, self.cancel))
