"""Offline tests for the loopback local-model report questions (no network)."""
import json
import os
import unittest
from unittest import mock

import report_chat_local as local
from report_chat_auth import SignInError
from report_chat_facts import ReportQuestionError
from report_chat_inference import InferenceError


def fixture_runs():
    urls = [
        ["https://a.example.com/", "a.example.com", "200", "Path", "gau", "", "nginx", "", ""],
        ["https://a.example.com/admin", "a.example.com", "404", "Path", "katana", "🆕 NEW", "", "", ""],
        ["https://b.example.com/api", "b.example.com", "500", "API", "waybackurls", "", "", "", ""],
        ["https://b.example.com/missing", "b.example.com", "", "Path", "gau", "", "", "", ""],
    ]
    run = {"generated": "2026-12-13T00:00:00+09:00", "scope": ["a.example.com", "b.example.com"],
           "urls": urls, "assets": [], "scripts": [], "images": [],
           "changes": [["https://a.example.com/admin", "403", "404"]],
           "reviews": [["https://b.example.com/api", "investigating", "ohjun", "500 재현 확인 필요"]],
           "secrets": [], "items": [], "groups": [], "suggestions": {}, "model_calls": 0,
           "reviewed": False, "extra": []}
    return [run]


class FakeReply:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode()

    def read(self, size=-1):
        return self._data if size is None or size < 0 else self._data[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeOpener:
    def __init__(self, payload):
        self.payload = payload

    def open(self, request, timeout=None):
        return FakeReply(self.payload)


class EndpointTests(unittest.TestCase):
    def test_loopback_only(self):
        with mock.patch.dict(os.environ, {"LOCAL_LLM_BASE": "https://api.example.com"}):
            with self.assertRaises(InferenceError):
                local.call_model("s", "{}")

    def test_rejects_credentials_and_paths(self):
        for base in ("http://user@127.0.0.1:8731", "http://127.0.0.1:8731/evil", "ftp://127.0.0.1:8731"):
            with mock.patch.dict(os.environ, {"LOCAL_LLM_BASE": base}):
                with self.assertRaises(InferenceError):
                    local._endpoint()

    def test_default_halogen_endpoint(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            url, model = local._endpoint()
            self.assertEqual(url, "http://127.0.0.1:8731/v1/chat/completions")
            self.assertEqual(model, "halogen-qwen3.8-flash-next")


class CallModelTests(unittest.TestCase):
    def test_parses_content_and_strips(self):
        opener = FakeOpener({"choices": [{"message": {"content": "  답변  ", "reasoning_content": "생략"}}]})
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(local, "build_opener", return_value=opener):
            self.assertEqual(local.call_model("s", "{}"), "답변")

    def test_rejects_oversized_answer(self):
        opener = FakeOpener({"choices": [{"message": {"content": "가" * (local.MAX_ANSWER_CHARS + 1)}}]})
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(local, "build_opener", return_value=opener):
            with self.assertRaises(InferenceError):
                local.call_model("s", "{}")

    def test_rejects_malformed_payload(self):
        opener = FakeOpener({"unexpected": True})
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(local, "build_opener", return_value=opener):
            with self.assertRaises(InferenceError):
                local.call_model("s", "{}")


class TierRoutingTests(unittest.TestCase):
    def setUp(self):
        self.runs = fixture_runs()

    def test_tier1_metric_question(self):
        with mock.patch.object(local, "call_model", return_value="1234건입니다") as model:
            answer, sources = local.answer_local(self.runs, "전체 URL 수 몇 개?", 0)
        self.assertEqual(answer, "1234건입니다")
        self.assertTrue(sources[0]["label"].startswith("선택한 실행"))
        facts = json.loads(model.call_args[0][1])
        self.assertEqual(facts["intent"], "url_count")
        self.assertEqual(facts["current"], {"url_count": 4})

    def test_tier2_status_list(self):
        with mock.patch.object(local, "call_model", return_value="404 한 건") as model:
            answer, sources = local.answer_local(self.runs, "4xx 목록 보여줘", 0)
        facts = json.loads(model.call_args[0][1])
        self.assertEqual(facts["intent"], "table")
        self.assertEqual(facts["filter"], "http_4xx")
        self.assertEqual([row[0] for row in facts["rows"]], ["https://a.example.com/admin"])
        self.assertIn("HTTP 4xx", sources[0]["label"])

    def test_tier2_new_and_host_filter(self):
        with mock.patch.object(local, "call_model", return_value="ok") as model:
            local.answer_local(self.runs, "a.example.com 신규 URL 목록 알려줘", 0)
        facts = json.loads(model.call_args[0][1])
        self.assertEqual(facts["filter"], "new")
        self.assertEqual([row[0] for row in facts["rows"]], ["https://a.example.com/admin"])

    def test_tier2_truncation(self):
        run = fixture_runs()[0]
        run["urls"] += [[f"https://c.example.com/p{i}", "c.example.com", "404", "Path", "gau", "", "", "", ""]
                        for i in range(local.MAX_TABLE_ROWS + 50)]
        with mock.patch.object(local, "call_model", return_value="ok") as model:
            local.answer_local([run], "4xx 목록", 0)
        facts = json.loads(model.call_args[0][1])
        self.assertLessEqual(len(facts["rows"]), local.MAX_TABLE_ROWS)
        self.assertTrue(facts["truncated"])
        self.assertEqual(facts["returned"], len(facts["rows"]))

    def test_tier3_freeform_retrieval(self):
        with mock.patch.object(local, "call_model", return_value="메모 확인") as model:
            answer, sources = local.answer_local(self.runs, "500 재현 확인 필요 메모가 붙은 주소 뭐야", 0)
        facts = json.loads(model.call_args[0][1])
        self.assertEqual(facts["intent"], "freeform")
        self.assertTrue(any("b.example.com/api" in entry["url"] for entry in facts["context"]))
        self.assertIn("본문 검색", sources[0]["label"])

    def test_unanswerable_question_is_refused(self):
        with self.assertRaises(ReportQuestionError):
            local.answer_local(self.runs, "zzz qqq", 0)

    def test_invalid_run_index(self):
        with self.assertRaises(ReportQuestionError):
            local.answer_local(self.runs, "전체 URL 수", 5)


class RiskCandidateTests(unittest.TestCase):
    def setUp(self):
        run = fixture_runs()[0]
        run["urls"] = run["urls"] + [
            ["https://a.example.com/login?redirect=http://evil.example", "a.example.com", "200", "Path", "gau", "", "", "", ""],
            ["https://b.example.com/.env", "b.example.com", "403", "Path", "gau", "", "", "", ""],
        ]
        self.runs = [run]

    def test_risk_question_lists_candidates(self):
        with mock.patch.object(local, "call_model", return_value="후보 목록") as model:
            answer, sources = local.answer_local(self.runs, "취약점 찾아줘", 0)
        facts = json.loads(model.call_args[0][1])
        self.assertEqual(facts["intent"], "risk_candidates")
        urls = [row[0] for row in facts["rows"]]
        self.assertIn("https://a.example.com/admin", urls)
        self.assertIn("https://a.example.com/login?redirect=http://evil.example", urls)
        self.assertIn("https://b.example.com/.env", urls)
        self.assertIn("인증·관리 경로", facts["matched"])
        self.assertIn("리다이렉트 파라미터", facts["matched"])
        self.assertIn("설정·백업·시크릿 파일", facts["matched"])
        self.assertIn("취약점 후보", sources[0]["label"])
        self.assertIn("판정", sources[0]["value"])

    def test_risk_question_honours_host_filter(self):
        with mock.patch.object(local, "call_model", return_value="ok") as model:
            local.answer_local(self.runs, "b.example.com 취약점 후보 찾아줘", 0)
        facts = json.loads(model.call_args[0][1])
        self.assertEqual([row[0] for row in facts["rows"]], ["https://b.example.com/.env"])

    def test_risk_rows_carry_matched_labels(self):
        with mock.patch.object(local, "call_model", return_value="ok") as model:
            local.answer_local(self.runs, "의심스러운 URL 정리해줘", 0)
        facts = json.loads(model.call_args[0][1])
        labels = {row[0]: row[2] for row in facts["rows"]}
        self.assertIn("인증·관리 경로", labels["https://a.example.com/admin"])

    def test_risk_question_without_candidates_falls_through(self):
        run = fixture_runs()[0]
        run["urls"] = [["https://clean.example.com/", "clean.example.com", "200", "Path", "gau", "", "", "", ""]]
        with mock.patch.object(local, "call_model", return_value="ok"):
            with self.assertRaises(ReportQuestionError) as caught:
                local.answer_local([run], "시크릿 노출 위험 찾아줘", 0)
        self.assertIn("취약점 후보", str(caught.exception))


class LocalAuthTests(unittest.TestCase):
    def test_local_auth_contract(self):
        auth = local.LocalAuth()
        self.assertTrue(auth.connected)
        self.assertEqual(auth.access_token(), "local")
        with self.assertRaises(SignInError):
            auth.begin("http://127.0.0.1/cb")
        auth.sign_out()

    def test_ask_local_validates_facts(self):
        with self.assertRaises(ValueError):
            local.ask_local("local", {"not": "facts"})


if __name__ == "__main__":
    unittest.main()
