"""Answer saved-report questions with a loopback OpenAI-compatible model.

Three evidence tiers, widest last, each bounded:
1. metric   — validated numeric aggregates only (same surface as the ChatGPT path)
2. table    — a filtered slice of the URL table (URLs leave the report; loopback only)
3. freeform — lexically retrieved report rows as context (URLs and notes leave)
Tiers 2 and 3 run only when the operator passed --local-llm, so report content
never reaches a model that the cloud path would have refused.
"""
import json
import os
import re
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from local_review import NoRedirect
from report_chat_auth import SignInError
from report_chat_facts import ReportQuestionError, build_question, validate_facts
from report_chat_inference import INSTRUCTIONS, InferenceError
from report_observations import numeric_status

DEFAULT_BASE = "http://127.0.0.1:8731"
DEFAULT_MODEL = "halogen-qwen3.8-flash-next"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
MODEL_TIMEOUT = 180
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ANSWER_CHARS = 4000
MAX_FACTS_BYTES = 32 * 1024
MAX_TABLE_ROWS = 200
MAX_CONTEXT_ROWS = 40
MAX_CELL_CHARS = 300
MAX_URL_CHARS = 500
LOCAL_HELP = ("지표(전체 URL, HTTP 2xx~5xx, 미기록, 중복, 이전 실행 비교), 필터 목록"
              " (예: \"4xx 목록\"), 취약점 후보(예: \"취약점 찾아줘\"), 또는 보고서 기록에 대한 키워드 질문을 해보세요.")

TABLE_INSTRUCTIONS = """저장된 수집 보고서에서 필터로 고른 URL 표만 근거로 답한다.
rows의 각 행은 [URL, HTTP 상태, 신규 표시]이며 filter는 적용한 필터다.
표에 없는 주소, 상태, 원인은 추정하지 않는다. truncated가 true면 일부만 전달된 것이다.
취약점 판정, 공격이나 재현 방법, 추가 요청 권장은 하지 않는다. 답변은 1,200자 이내 한국어 일반 텍스트로 쓰고,
URL 나열이 길어지면 대표 항목 25개만 정리하고 나머지는 건수로 요약한다."""

FREEFORM_INSTRUCTIONS = """질문에 답할 때 context의 저장된 관찰 기록만 근거로 사용한다.
context는 URL 행(urls), 상태 변경(changes), 검토 메모(reviews), 확정 취약점(findings)으로 이루어진다.
기록에 없는 사실, 추정, 취약점 판정, 공격·재현 방법, 추가 요청 권장은 포함하지 않는다.
근거가 부족하면 부족하다고 말한다. 답변은 1,200자 이내 한국어 일반 텍스트로 쓰고,
URL 나열이 길어지면 대표 항목 25개만 정리하고 나머지는 건수로 요약한다."""

RISK_INSTRUCTIONS = """저장된 URL 수집 기록에서 취약점 '후보' 문자열 패턴으로만 고른 표다.
rows의 각 행은 [URL, HTTP 상태, 일치한 패턴]이고 matched는 패턴별 전체 건수다.
이 표는 취약점 판정이 아니라 패턴 일치만 담는다. 취약점 확정, 공격이나 재현 방법,
추가 요청 권장은 하지 않고 '후보로 확인됐다'는 표현만 쓴다. 기록에 없는 위험 추정은 하지 않는다.
답변은 1,200자 이내 한국어 일반 텍스트로 쓰고, URL 나열이 길어지면 대표 항목 25개만 정리하고 나머지는 건수로 요약한다."""

LIST_INTENT = re.compile(r"목록|리스트|정리|보여\s*줘|알려\s*줘|찾아\s*줘|어떤\s*(?:것|url|주소)|\blist\b|\bshow\b|\bwhich\b", re.I)
RISK_INTENT = re.compile(r"취약점|위험|의심|노출|민감|계정\s*탈취|무단|인젝션|시크릿"
                         r"|\bvulnerab\w*|\brisk\w*|\bsuspicious\b|\bexposed\b|\bsensitive\b|\bleak\b", re.I)
RISK_PATTERNS = (
    ("리다이렉트 파라미터", re.compile(r"[?&](?:url|redir(?:ect)?|redirect_uri|next|dest(?:ination)?|target"
                                     r"|return(?:_?url)?|goto|continue)=", re.I)),
    ("인증·관리 경로", re.compile(r"(?:^|/)(?:login|logon|signin|signup|register|auth|oauth|sso|password|passwd"
                                 r"|account|admin|administrator|console|manager|dashboard|setup|wp-admin|phpmyadmin)(?:[./?#]|$)", re.I)),
    ("설정·백업·시크릿 파일", re.compile(r"\.(?:env|ini|cfg|conf|config|bak|backup|old|save|swp|sql|db|sqlite3?|log"
                                        r"|key|pem|crt|p12|pfx|yml|yaml)(?:$|[?#])"
                                        r"|(?:^|/)(?:\.env|\.git|\.svn|web\.config|wp-config\.php)(?:$|[/?#])", re.I)),
    ("토큰·키 파라미터", re.compile(r"[?&](?:token|api[_-]?key|apikey|secret|access[_-]?token|session[_-]?id"
                                   r"|jsessionid|password|pwd|auth(?:_?token)?)=", re.I)),
    ("주입 흔적 문자열", re.compile(r"(?:<script|on(?:error|load)\s*=|union\s+select|'\s*or\s+|%27|%3cscript|\.\./|%2e%2e)", re.I)),
    ("서버 사이드 스크립트", re.compile(r"\.(?:php|asp|aspx|jsp|jspx|cgi|action)(?:$|[?#])", re.I)),
)
HOST_TOKEN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")
TOKEN = re.compile(r"[a-z0-9][a-z0-9._/-]{1,}|[가-힣]{2,}")
TABLE_FILTERS = (
    ("http_4xx", "HTTP 4xx", re.compile(r"(?<![a-z0-9])4\s*xx|클라이언트\s*오류", re.I), "4"),
    ("http_5xx", "HTTP 5xx", re.compile(r"(?<![a-z0-9])5\s*xx|서버\s*오류", re.I), "5"),
    ("http_2xx", "HTTP 2xx", re.compile(r"(?<![a-z0-9])2\s*xx|성공\s*응답", re.I), "2"),
    ("http_3xx", "HTTP 3xx", re.compile(r"(?<![a-z0-9])3\s*xx|리다이렉트", re.I), "3"),
)
MISSING_FILTER = ("missing_status", "상태 미기록", re.compile(r"미기록|미확인|상태\s*(?:가\s*)?없", re.I))
NEW_FILTER = ("new", "신규 URL", re.compile(r"신규|새로|🆕|\bnew\b", re.I))


class LocalAuth:
    """A loopback model needs no sign-in; the dashboard shows a connected state."""

    connected = True

    def access_token(self):
        return "local"

    def begin(self, redirect_uri):
        raise SignInError("로컬 모델 모드에서는 로그인하지 않습니다.")

    def complete(self, query):
        raise SignInError("로컬 모델 모드에서는 로그인하지 않습니다.")

    def sign_out(self):
        pass


def _endpoint():
    base = os.environ.get("LOCAL_LLM_BASE", DEFAULT_BASE).strip().rstrip("/")
    model = os.environ.get("LOCAL_LLM_MODEL", DEFAULT_MODEL).strip()
    parsed = urlsplit(base)
    if (parsed.scheme not in ("http", "https") or parsed.hostname not in LOOPBACK
            or parsed.username or parsed.password or parsed.port is None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment
            or not model or not model.isprintable() or len(model) > 128):
        raise InferenceError("로컬 모델은 루프백 주소(예: http://127.0.0.1:8731)에만 연결할 수 있습니다.")
    return base + "/v1/chat/completions", model


def call_model(system, user_json):
    """One non-streaming chat completion; only message content is read back."""
    url, model = _endpoint()
    body = json.dumps({"model": model, "temperature": 0, "stream": False,
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user_json}]},
                      ensure_ascii=False).encode("utf-8")
    request = Request(url, data=body, headers={"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=MODEL_TIMEOUT) as reply:
            raw = reply.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise InferenceError("로컬 모델 응답이 너무 큽니다.")
            payload = json.loads(raw)
    except InferenceError:
        raise
    except (OSError, ValueError, RecursionError):
        raise InferenceError("로컬 모델에서 답변을 가져오지 못했습니다.") from None
    choices = payload.get("choices") if isinstance(payload, dict) else None
    message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    answer = content.strip() if isinstance(content, str) else ""
    if not answer or len(answer) > MAX_ANSWER_CHARS:
        raise InferenceError("로컬 모델 답변이 비어 있거나 너무 깁니다.")
    return answer


def ask_local(access_token, facts):
    """Tier 1: answer from validated numeric aggregates only."""
    clean = validate_facts(facts)
    return call_model(INSTRUCTIONS, json.dumps(clean, ensure_ascii=False, separators=(",", ":")))


def _valid_row(row):
    return (isinstance(row, (list, tuple)) and row and isinstance(row[0], str)
            and row[0].lower().startswith(("http://", "https://")))


def _cell(value):
    return str(value)[:MAX_CELL_CHARS] if isinstance(value, str) else ""


def _fit(payload):
    """Drop trailing rows until the serialized facts fit the transfer budget."""
    rows = payload["rows"] if "rows" in payload else payload["context"]
    while rows and len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > MAX_FACTS_BYTES:
        rows.pop()
    if "returned" in payload:
        payload["returned"] = len(rows)
    return payload


def build_table(runs, question, run_index):
    """Tier 2: a filtered URL slice for list questions, or None."""
    run = runs[run_index]
    normalized = " ".join(question.split()).lower()
    hosts = set(HOST_TOKEN.findall(normalized))
    for key, label, pattern, family in TABLE_FILTERS:
        if not pattern.search(normalized):
            continue
        break
    else:
        key = label = pattern = family = None
    if key is None:
        if MISSING_FILTER[2].search(normalized):
            key, label, pattern = MISSING_FILTER[:3]
        elif NEW_FILTER[2].search(normalized):
            key, label, pattern = NEW_FILTER[:3]
        else:
            return None
    rows = []
    for row in run["urls"]:
        if not _valid_row(row):
            continue
        status = str(row[2]) if len(row) > 2 else ""
        if key in ("http_2xx", "http_3xx", "http_4xx", "http_5xx"):
            if not numeric_status(status) or status[0] != family:
                continue
        elif key == "missing_status":
            if numeric_status(status):
                continue
        elif key == "new" and not (len(row) > 5 and row[5] == "🆕 NEW"):
            continue
        host = str(row[1]) if len(row) > 1 else ""
        if hosts and not any(token in host for token in hosts):
            continue
        rows.append([row[0][:MAX_URL_CHARS], status if numeric_status(status) else "—",
                     "NEW" if len(row) > 5 and row[5] == "🆕 NEW" else ""])
    if not rows:
        return None
    total = len(rows)
    facts = {"intent": "table", "filter": key, "total": total,
             "returned": min(total, MAX_TABLE_ROWS), "truncated": total > MAX_TABLE_ROWS,
             "rows": rows[:MAX_TABLE_ROWS]}
    facts = _fit(facts)
    sources = [{"label": f"URL 목록 · {label} · {total}건",
                "value": f"보고서의 URL 표에서 {label} 조건으로 {facts['returned']}건"
                         f"{'(전체 ' + str(total) + '건 중 일부)' if facts['truncated'] else ''}을 로컬 모델에 전달했습니다."}]
    return facts, sources


def _documents(run):
    """Searchable (url, text) pairs from every recorded observation section."""
    docs = []
    for row in run["urls"]:
        if _valid_row(row):
            parts = [row[0]] + [part for part in row[1:9] if isinstance(part, str)]
            docs.append((row[0][:MAX_URL_CHARS], " ".join(parts).lower()))
    for row in run["changes"]:
        if isinstance(row, (list, tuple)) and row and isinstance(row[0], str):
            docs.append((row[0][:MAX_URL_CHARS], "상태 변경 " + " ".join(str(part) for part in row).lower()))
    for row in run["reviews"]:
        if isinstance(row, (list, tuple)) and row and isinstance(row[0], str):
            docs.append((row[0][:MAX_URL_CHARS], "검토 메모 " + " ".join(str(part) for part in row).lower()))
    for finding in run.get("verifiedFindings") or []:
        if isinstance(finding, dict) and isinstance(finding.get("url"), str):
            docs.append((finding["url"][:MAX_URL_CHARS],
                         "확정 취약점 " + " ".join(str(finding.get(key, "")) for key in
                                                  ("title", "cvssVersion", "cvssScore", "evidence")).lower()))
    return docs


def retrieve(runs, question, run_index):
    """Tier 3: lexically matched report rows as freeform context, or None."""
    tokens = {token for token in TOKEN.findall(" ".join(question.split()).lower()) if len(token) >= 2}
    if not tokens:
        return None
    scored = []
    for url, text in _documents(runs[run_index]):
        score = sum(1 for token in tokens if token in text)
        if score:
            scored.append((score, url, text))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1]))
    context = [{"url": url, "detail": text[:MAX_CELL_CHARS]} for _, url, text in scored[:MAX_CONTEXT_ROWS]]
    facts = _fit({"intent": "freeform", "question": question[:1000], "context": context})
    preview = "\n".join(entry["url"] for entry in facts["context"][:10])
    sources = [{"label": f"보고서 본문 검색 · {len(facts['context'])}건 일치",
                "value": preview + ("\n…" if len(facts["context"]) > 10 else "")}]
    return facts, sources


def build_risk_candidates(runs, question, run_index):
    """Risk-word questions: URL rows matching candidate patterns, or None."""
    normalized = " ".join(question.split()).lower()
    hosts = set(HOST_TOKEN.findall(normalized))
    matched_totals = {}
    scored = []
    for row in runs[run_index]["urls"]:
        if not _valid_row(row):
            continue
        url = row[0]
        host = str(row[1]) if len(row) > 1 else ""
        if hosts and not any(token in host for token in hosts):
            continue
        labels = [label for label, pattern in RISK_PATTERNS if pattern.search(url)]
        if not labels:
            continue
        for label in labels:
            matched_totals[label] = matched_totals.get(label, 0) + 1
        status = str(row[2]) if len(row) > 2 else ""
        scored.append(([-len(labels), url],
                       [url[:MAX_URL_CHARS], status if numeric_status(status) else "—", "·".join(labels)]))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0])
    rows = [row for _, row in scored]
    total = len(rows)
    facts = {"intent": "risk_candidates", "matched": matched_totals, "total": total,
             "returned": min(total, MAX_TABLE_ROWS), "truncated": total > MAX_TABLE_ROWS,
             "rows": rows[:MAX_TABLE_ROWS]}
    facts = _fit(facts)
    preview = " · ".join(f"{label} {count}건" for label, count in matched_totals.items())
    sources = [{"label": f"취약점 후보 · {total}건",
                "value": f"URL 기록에서 후보 패턴({preview})으로 {facts['returned']}건을 로컬 모델에 전달했습니다. "
                         "패턴 일치만 전달한 것으로, 판정 근거는 아닙니다."}]
    return facts, sources


def answer_local(runs, question, run_index):
    """Route a question to the narrowest tier that can answer it."""
    if type(run_index) is not int or not 0 <= run_index < len(runs):
        raise ReportQuestionError("선택한 실행을 확인한 뒤 다시 질문해 주세요.")
    if not isinstance(question, str) or not 0 < len(question) <= 1000:
        raise ReportQuestionError(LOCAL_HELP)
    if RISK_INTENT.search(question):
        candidates = build_risk_candidates(runs, question, run_index)
        if candidates is not None:
            facts, sources = candidates
            return call_model(RISK_INSTRUCTIONS, json.dumps(facts, ensure_ascii=False)), sources
    if LIST_INTENT.search(question):
        table = build_table(runs, question, run_index)
        if table is not None:
            facts, sources = table
            return call_model(TABLE_INSTRUCTIONS, json.dumps(facts, ensure_ascii=False)), sources
    try:
        facts, sources = build_question(runs, question, run_index)
    except ReportQuestionError:
        found = retrieve(runs, question, run_index)
        if found is None:
            raise ReportQuestionError(LOCAL_HELP) from None
        facts, sources = found
        return call_model(FREEFORM_INSTRUCTIONS, json.dumps(facts, ensure_ascii=False)), sources
    return call_model(INSTRUCTIONS, json.dumps(facts, ensure_ascii=False, separators=(",", ":"))), sources
