"""Authenticated loopback control plane. A URL fragment bootstraps the browser."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import time

import duet_ui


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, session, port, previews=None):
        self.previews = previews
        self.session = session
        self.token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.url = "http://" + self.host + "/#" + self.token

    def state(self):
        state = self.session.state()
        views = self.previews
        if views is not None:
            state["previews"] = views.urls if views.active() else {}
        return state


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def _allow(self, private=True):
        host = self.server.host
        if (self.headers.get_all("Host") != [host]
                or self.headers.get("Origin", "http://" + host) != "http://" + host
                or (private and not secrets.compare_digest(
                    self.headers.get("Authorization","").encode(),
                    ("Bearer "+self.server.token).encode()))):
            self._json({"error":"인증 링크를 다시 여세요."},403)
            return False
        return True

    def _start(self, code, kind, length=None):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        frames = ""
        views = self.server.previews
        if self.path == "/preview" and views:
            frames = "frame-src " + " ".join(views.urls.values()) + "; "
        self.send_header("Content-Security-Policy", frames +
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                         "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if length is not None:
            self.send_header("Content-Length",str(length))
        self.end_headers()

    def _body(self, text, mime, code=200):
        body = text.encode()
        self._start(code,mime,len(body))
        self.wfile.write(body)

    def _json(self, value, code=200):
        self._body(json.dumps(value,ensure_ascii=False),"application/json",code)

    def do_GET(self):
        static = {"/":("HTML","text/html"),"/style.css":("CSS","text/css"),"/app.js":("JS","text/javascript")}
        static["/?preview=1"] = static["/"]
        pages = {"/preview":("preview.html","text/html"), "/preview.css":("preview.css","text/css"),
                 "/preview.js":("preview.js","text/javascript")} if self.server.previews else {}
        if not self._allow(self.path not in static and self.path not in pages):
            return
        if self.path in static:
            asset, mime = static[self.path]
            self._body(getattr(duet_ui,asset),mime)
        elif self.path in pages:
            filename, mime = pages[self.path]
            self._body((Path(__file__).resolve().parents[1]/"web"/filename).read_text(encoding="utf8"), mime)
        elif self.path == "/state":
            self._json(self.server.state())
        elif self.path == "/events":
            self._stream()
        else:
            self._json({},404)

    def _stream(self):
        self._start(200, "text/event-stream")
        prior = None
        heartbeat = time.monotonic()
        try:
            while self.server.session.fd is not None:
                state = self.server.state()
                if prior != state:
                    doc = json.dumps(state, ensure_ascii=False)
                    self.wfile.write(("data: "+doc+"\n\n").encode())
                    prior = state
                    heartbeat = time.monotonic()
                elif time.monotonic() - heartbeat > 5:
                    self.wfile.write(b": heartbeat\n\n")
                    heartbeat = time.monotonic()
                time.sleep(.4)
        except (ConnectionError, OSError):
            return

    def do_POST(self):
        if not self._allow():
            return
        if self.path != "/action":
            self._json({},404)
            return
        try:
            length = int(self.headers.get("Content-Length",0))
            if (self.headers.get_content_type() != "application/json"
                    or not 0 < length <= 8 * 1024 * 1024 or "Transfer-Encoding" in self.headers):
                raise ValueError("JSON 요청 형식을 확인하세요.")
            body = self.rfile.read(length).decode("utf-8")
            request = json.loads(body)
            json.dumps(request,ensure_ascii=False).encode()
            if length > 65536 and (not isinstance(request, dict) or request.get('action') != 'merge'):
                raise ValueError("요청 크기를 확인하세요.")
            self.server.session.action(request)
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            self._json({"error":"잘못된 JSON입니다."},400)
        except ValueError as exc:
            self._json({"error":str(exc)},409)
        except Exception:
            self._json({"error":"세션 상태를 확인하세요."},500)
        else:
            self._json({"ok":True})
