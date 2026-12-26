"""Optional loopback narration for document counts. No document text is accepted."""
import http.client
import json
import os
import socket
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit


_DEFAULT_MODEL = "halogen-qwen3.8-flash-next"
_FIELDS = {"total", "unique", "duplicates", "recorded"}
_OPEN_FIELDS = {"overdue", "unassigned", "awaiting", "highOpen"}
_MANAGEMENT_FIELDS = _OPEN_FIELDS | {"total", "closed", "reopened", "assessed", "passed"}
_LIMIT = 2 * 1024 * 1024
_PROMPT = (
    "한국어로 문서의 기록 현황만 설명하세요. total은 전체 행, unique는 고유 항목, "
    "duplicates는 중복 행, recorded는 고유 항목 중 기록이 있는 수입니다. "
    "null은 미집계이며 0과 다릅니다. 제공된 숫자만 사용하고 원인이나 추이를 추측하지 마세요. "
    "style 값이 brief이면 한 문장으로 요약하고 quality이면 누락된 정보와 기록 현황을 "
    "세 문장 이내로 설명하세요. 서식 없이 본문만 출력하세요."
)
_MANAGEMENT_PROMPT = (
    "경영진이 읽을 한국어 업무 현황을 세 문장 이내로 작성하세요. "
    "total은 전체 업무, closed는 완료, reopened는 재개된 업무입니다. "
    "미완료 업무 중 overdue는 기한 경과, unassigned는 담당자 미지정, "
    "awaiting은 검토 대기, highOpen은 우선순위가 높은 업무입니다. "
    "이 항목들은 겹칠 수 있으니 합산하지 마세요. assessed는 평가 수, passed는 그중 통과 수입니다. "
    "주어진 숫자만 사용해 현황을 요약하고 필요한 경우에만 담당자 배정, 일정 확인, 증빙 검토 중 "
    "집계에 근거한 다음 조치를 짧게 권하세요. 원인, 추이, 이름, 날짜를 추측하지 마세요."
)


def _model():
    return os.getenv("LOCAL_LLM_MODEL", "").strip() or _DEFAULT_MODEL


def _connection():
    try:
        base = urlsplit(os.getenv("LOCAL_LLM_BASE", "http://127.0.0.1:8731").strip())
        host = base.hostname
        port = base.port
        if (host not in ("localhost", "127.0.0.1", "::1") or base.scheme not in ("http", "https")
                or base.username is not None or base.query or base.fragment
                or base.path.rstrip("/") not in ("", "/v1") or port == 0):
            raise ValueError
    except ValueError:
        raise ValueError("로컬 모델 주소와 포트를 확인해 주세요.") from None
    # A literal address and a direct connection avoid host resolution, proxies and redirects.
    cls = http.client.HTTPSConnection if base.scheme == "https" else http.client.HTTPConnection
    return cls("127.0.0.1" if host == "localhost" else host, port, timeout=1.5)


def status():
    """Check that the local listener is reachable, without generating any text."""
    conn = _connection()
    try:
        conn.connect()
        connected = True
    except OSError:
        connected = False
    finally:
        conn.close()
    return {"model": _model(), "connected": connected}


def _count(value):
    return type(value) is int and 0 <= value < 2 ** 53


def _check(facts):
    if type(facts) is dict and facts.get("style") == "management":
        if (set(facts) != _MANAGEMENT_FIELDS | {"style"}
                or any(not _count(facts[k]) or facts[k] > 1_000_000 for k in _MANAGEMENT_FIELDS)):
            raise ValueError("업무 현황 집계에는 0부터 100만까지의 정수만 입력할 수 있습니다.")
        remaining = facts["total"] - facts["closed"]
        if (remaining < 0 or any(facts[k] > remaining for k in _OPEN_FIELDS)
                or facts["reopened"] > facts["total"] or facts["passed"] > facts["assessed"]):
            raise ValueError("업무 및 평가 건수의 집계 기준을 확인해 주세요.")
        return
    if (type(facts) is not dict or set(facts) != _FIELDS | {"style"}
            or facts["style"] not in ("brief", "quality")
            or any(facts[k] is not None and not _count(facts[k]) for k in _FIELDS)):
        raise ValueError("요약에 필요한 집계 항목과 형식을 확인해 주세요.")
    t, u, d, r = (facts[k] for k in ("total", "unique", "duplicates", "recorded"))
    if ((t is not None and ((u or 0) > t or (d or 0) + (r or 0) > t))
            or (u is not None and (r or 0) > u)
            or (None not in (t, u, d) and t != u + d)
            or (u == 0 and (t or d)) or (t and d == t)):
        raise ValueError("전체, 고유, 중복, 기록 건수가 일치하지 않습니다.")


@contextmanager
def _interruptible(conn, cancel):
    """Interrupt blocked reads even when a model has not returned its first token."""
    conn.connect()
    sock = conn.sock
    sock.settimeout(180)
    done = threading.Event()

    def watch():
        while not done.wait(0.05):
            if cancel.is_set():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return

    worker = threading.Thread(target=watch, daemon=True)
    worker.start()
    try:
        yield
    finally:
        done.set()
        conn.close()
        worker.join()


def _packets(response):
    if response.headers.get_content_type() != "text/event-stream":
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError
        yield json.loads(raw)
        return
    remaining = _LIMIT
    while True:
        line = response.readline(remaining + 1)
        remaining -= len(line)
        if not line or remaining < 0:
            raise ValueError
        if line.startswith(b"data:"):
            data = line[5:].strip()
            if data == b"[DONE]":
                return
            if data:
                yield json.loads(data)


def explain(facts, cancel):
    """Yield text deltas and optional usage. Cancellation ends iteration quietly."""
    _check(facts)
    prompt = _MANAGEMENT_PROMPT if facts["style"] == "management" else _PROMPT
    payload = {"model": _model(), "temperature": 0, "max_tokens": 512, "messages": [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(facts, allow_nan=False)},
    ]}
    for stream in (True, False):
        if cancel.is_set():
            return
        conn = _connection()
        payload["stream"] = stream
        if stream:
            payload["stream_options"] = {"include_usage": True}
        else:
            payload.pop("stream_options", None)
        try:
            with _interruptible(conn, cancel):
                if cancel.is_set():
                    return
                conn.request("POST", "/v1/chat/completions", json.dumps(payload).encode(),
                             {"Content-Type": "application/json"})
                with conn.getresponse() as response:
                    if stream and response.status in (400, 422, 501):
                        continue
                    if response.status != 200:
                        raise RuntimeError("로컬 모델 요청을 처리하지 못했습니다. 모델 설정을 확인해 주세요.")
                    size, has_text = 0, False
                    for packet in _packets(response):
                        if cancel.is_set():
                            return
                        choices = packet.get("choices") or []
                        if choices:
                            choice = choices[0]
                            piece = (choice.get("delta") or choice.get("message") or {}).get("content")
                            if piece:
                                if not isinstance(piece, str) or size + len(piece) > 4000:
                                    raise ValueError
                                size += len(piece)
                                has_text |= bool(piece.strip())
                                yield {"text": piece}
                        usage = packet.get("usage") or {}
                        inp, out = usage.get("prompt_tokens"), usage.get("completion_tokens")
                        if _count(inp) and _count(out):
                            yield {"inputTokens": inp, "outputTokens": out}
                    if not has_text:
                        raise ValueError
                    return
        except (OSError, http.client.HTTPException, ValueError, TypeError,
                AttributeError, KeyError, RecursionError):
            if cancel.is_set():
                return
            raise RuntimeError("로컬 모델 응답을 받지 못했습니다. 연결과 응답 형식을 확인해 주세요.") from None
