"""Start Report Center or export a self-contained reader. Python 3.10+, stdlib."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import threading
import webbrowser

if __package__:
    from . import narration
else:
    import narration


ROOT = Path(__file__).resolve().parent


def document(token=""):
    def source(name):
        return (ROOT / name).read_text(encoding="utf-8")

    page = source("template.html")
    for name in ("style.css", "metrics.js", "shelf.js", "insights.js", "layout.js", "overview.js",
                 "archive.js", "assistant.js", "app.js"):
        body = source(name)
        if name.endswith(".js"):
            body = body.replace("</script", r"<\/script")
        page = page.replace(f"/* {name} */", body)
    return page.replace("{{SESSION}}", token).encode("utf-8")


class Center(ThreadingHTTPServer):
    def __init__(self, port):
        self.token = secrets.token_urlsafe(24)
        self.body = document(self.token)
        self.lock = threading.Lock()
        self.jobs = {}
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"

    def server_close(self):
        with self.lock:
            for job in self.jobs.values():
                job.set()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, mime="application/json", size=None):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.end_headers()

    def emit(self, data):
        self.wfile.write((json.dumps(data, ensure_ascii=False) + "\n").encode())
        self.wfile.flush()

    def reply(self, code, **data):
        self.respond(code)
        self.emit(data)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != self.server.host:
            return self.reply(404, error="페이지를 찾을 수 없습니다.")
        self.respond(200, "text/html", len(self.server.body))
        self.wfile.write(self.server.body)

    def do_POST(self):
        server = self.server
        if (self.headers.get("Host") != server.host or self.headers.get("Origin") != server.origin
                or self.headers.get("X-Report-Center") != server.token
                or self.headers.get_content_type() != "application/json"):
            return self.reply(403, error="페이지를 새로 열어 주세요.")
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= 1024:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if type(data) is not dict:
                raise ValueError
        except (ValueError, RecursionError):
            return self.reply(400, error="요청 형식이 올바르지 않습니다.")
        if self.path == "/status":
            try:
                return self.reply(200, **narration.status())
            except ValueError as exc:
                return self.reply(400, error=str(exc))
        job = data.pop("job", None)
        if not isinstance(job, str) or not 1 <= len(job) <= 64:
            return self.reply(400, error="작업 번호를 확인해 주세요.")
        with server.lock:
            if self.path == "/cancel":
                if job in server.jobs:
                    server.jobs[job].set()
                return self.reply(200, ok=True)
            if self.path != "/explain":
                return self.reply(404, error="지원하지 않는 작업입니다.")
            if server.jobs:
                return self.reply(409, error="다른 창의 요약이 끝난 후 다시 시도해 주세요.")
            cancel = server.jobs[job] = threading.Event()
        try:
            self.respond(200, "application/x-ndjson")
            try:
                for packet in narration.explain(data, cancel):
                    self.emit(packet)
                self.emit({"done": True, "cancelled": cancel.is_set()})
            except (ValueError, RuntimeError) as exc:
                self.emit({"error": str(exc)})
        except OSError:
            cancel.set()
        finally:
            with server.lock:
                del server.jobs[job]


def main():
    parser = argparse.ArgumentParser(description="Passive Scan with AI · 보고서 센터 3.0")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--export", type=Path, metavar="FILE.html", help="독립형 집계 뷰어 저장")
    args = parser.parse_args()
    if args.export:
        if args.export.suffix.lower() != ".html":
            parser.error("저장할 파일은 .html 형식이어야 합니다.")
        content = document()
        try:
            with args.export.open("xb") as out:
                out.write(content)
        except FileExistsError:
            parser.error("같은 이름의 파일이 있습니다. 새 파일 이름을 입력하세요.")
        return
    try:
        server = Center(args.port)
    except (OSError, OverflowError):
        parser.error("포트를 열 수 없습니다. 기존 창 또는 --port 설정을 확인해 주세요.")
    with server:
        print(server.origin, flush=True)
        if not args.no_open:
            webbrowser.open(server.origin)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
