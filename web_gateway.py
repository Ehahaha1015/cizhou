"""Local HTTP interface for the dictionary TCP service."""
import base64
from contextlib import contextmanager
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
from documents import DOCX_TYPE, MAX_UPLOAD, DocumentError, export_word, extract_document

ASSETS = Path(__file__).resolve().parent / "web"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/site.css": ("site.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
}
DIRECTIONS = ("zh-en", "zh-zh", "en-zh", "en-en")
COOKIE = "lingo_web_profile"
MAX_JSON = 48000
MAX_FRAME = 8193
MAX_TRANSLATION = 5700

ERROR_STATUS = {
    "INPUT": 400, "AI_CONFIG": 503, "BUSY": 503, "AI_BUSY": 503,
    "AI_TIMEOUT": 504, "AI_AUTH": 502, "AI_BALANCE": 502, "AI_RATE": 429,
    "AI_LIMIT": 422, "AI_REQUEST": 502, "AI_REPLY": 502,
    "AI_NETWORK": 502, "AI_UPSTREAM": 502, "DB": 503,
}


class ApiError(Exception):
    def __init__(self, code, message, status=None):
        super().__init__(message)
        self.code = code
        self.status = status or ERROR_STATUS.get(code, 502)


def field(value, maximum, multiline=False):
    allowed = (9, 10, 13) if multiline else ()
    if not isinstance(value, str) or not value.strip():
        raise ApiError("INPUT", "请填写必需字段")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ApiError("INPUT", "输入需要有效的 UTF-8 字符") from None
    if size > maximum:
        raise ApiError("INPUT", f"输入超过 {maximum} 个 UTF-8 字节")
    if any((ord(c) < 32 and ord(c) not in allowed) or 127 <= ord(c) <= 159 for c in value):
        raise ApiError("INPUT", "输入含有无效控制字符")
    return value


def receive(reader):
    raw = reader.readline(MAX_FRAME + 1)
    if len(raw) > MAX_FRAME or not raw.endswith(b"\n"):
        raise ValueError("Invalid backend frame")
    response = raw[:-1].decode("utf-8").split("\t")
    if response[0] == "ERR" and len(response) == 3:
        raise ApiError(response[1], response[2])
    return response


def command(sock, reader, *fields):
    sock.sendall(("\t".join(fields) + "\n").encode("utf-8"))
    response = receive(reader)
    if response[:2] != ["OK", fields[0]]:
        raise ValueError("Unexpected backend response")
    return response[2:]


def read_rows(reader, fields, max_rows, columns):
    if len(fields) != 1 or not fields[0].isdigit():
        raise ValueError("Invalid backend row count")
    total = int(fields[0])
    if not 0 <= total <= max_rows:
        raise ValueError("Unexpected backend row count")
    rows = []
    for _ in range(total):
        row = receive(reader)
        if len(row) != columns + 1 or row[0] != "ROW":
            raise ValueError("Unexpected backend data row")
        rows.append(row[1:])
    return rows


class Site(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, web_port, tcp_port, bind_host="127.0.0.1"):
        super().__init__((bind_host, web_port), Handler)
        self.tcp_port = tcp_port
        self.api_slots = threading.BoundedSemaphore(12)
        self.document_slots = threading.BoundedSemaphore(2)


class Handler(BaseHTTPRequestHandler):
    server_version = "Lingo"
    sys_version = ""

    def version_string(self):
        return self.server_version

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def log_message(self, *args):
        # Requested text and profile identifiers are never written to a request log.
        pass

    def respond(self, payload, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if getattr(self, "new_profile", None):
            self.send_header("Set-Cookie", f"{COOKIE}={self.new_profile}; Path=/; "
                                           "Max-Age=31536000; SameSite=Strict; HttpOnly")
        self.end_headers()
        self.wfile.write(payload)

    def respond_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.respond(data, "application/json; charset=utf-8", status)

    def check_host(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            raise ApiError("HOST", "请使用本机地址访问词舟", 403)
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{host}":
            raise ApiError("ORIGIN", "请求必须来自词舟工作台", 403)

    def profile(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            pass
        value = cookie[COOKIE].value if COOKIE in cookie else ""
        if re.fullmatch(r"[a-f0-9]{32}", value):
            return value
        self.new_profile = secrets.token_hex(16)
        return self.new_profile

    @contextmanager
    def session(self):
        profile = self.profile()
        if not self.server.api_slots.acquire(blocking=False):
            raise ApiError("BUSY", "服务繁忙，请稍后再试")
        try:
            with socket.create_connection(("127.0.0.1", self.server.tcp_port), 3) as sock:
                sock.settimeout(65)
                with sock.makefile("rb") as reader:
                    if command(sock, reader, "HELLO", profile) != ["1"]:
                        raise ValueError("Unexpected backend protocol")
                    yield sock, reader
        finally:
            self.server.api_slots.release()

    def body_bytes(self, maximum):
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdigit() or len(length) > 10:
            raise ApiError("INPUT", "请求长度无效")
        size = int(length)
        if not 0 < size <= maximum:
            raise ApiError("INPUT", "请求内容过长", 413)
        data = self.rfile.read(size)
        if len(data) != size:
            raise ApiError("INPUT", "请求内容不完整")
        return data

    def json_body(self, maximum=MAX_JSON):
        if self.headers.get_content_type() != "application/json":
            raise ApiError("INPUT", "请求格式应为 JSON", 415)
        try:
            data = json.loads(self.body_bytes(maximum).decode("utf-8"))
        except (ValueError, RecursionError):
            raise ApiError("INPUT", "无法读取 JSON 请求") from None
        if not isinstance(data, dict):
            raise ApiError("INPUT", "请求格式无效")
        return data

    def get_status(self):
        with self.session() as (sock, reader):
            counts = command(sock, reader, "STATS")
            if len(counts) != len(DIRECTIONS):
                raise ValueError("Unexpected backend statistics")
            ai = command(sock, reader, "AI_STATUS")
            if ai not in (["0"], ["1"]):
                raise ValueError("Unexpected translation availability")
        return {"connected": True, "aiConfigured": ai == ["1"],
                "counts": dict(zip(DIRECTIONS, map(int, counts)))}

    def get_history(self):
        with self.session() as (sock, reader):
            rows = read_rows(reader, command(sock, reader, "HISTORY", "100"), 100, 4)
        return {"history": [{"time": time, "direction": direction, "term": term, "hit": hit == "1"}
                            for time, direction, term, hit in rows]}

    def lookup(self, data):
        direction = data.get("direction")
        if direction not in DIRECTIONS:
            raise ApiError("INPUT", "请选择查词方向")
        term = field(data.get("term"), 120).strip()
        mode = data.get("mode", "exact")
        if mode not in ("exact", "prefix"):
            raise ApiError("INPUT", "请选择查词方式")
        args = ("LOOKUP", direction, term) if mode == "exact" else ("PREFIX", direction, term, "8")
        with self.session() as (sock, reader):
            rows = read_rows(reader, command(sock, reader, *args), 8, 4)
        return {"entries": [{"direction": key, "term": name, "definition": definition, "example": example}
                            for key, name, definition, example in rows]}

    def translate(self, data):
        source = field(data.get("source", "auto"), 96).strip()
        target = field(data.get("target"), 96).strip()
        original = field(data.get("text"), MAX_TRANSLATION, multiline=True).replace("\r\n", "\n")
        encoded = base64.b64encode(original.encode("utf-8")).decode("ascii")
        with self.session() as (sock, reader):
            rows = read_rows(reader, command(sock, reader, "TRANSLATE", source, target, encoded), 6, 1)
        if not rows:
            raise ValueError("Missing translation")
        combined = b"".join(base64.b64decode(row[0], validate=True) for row in rows)
        return {"translation": combined.decode("utf-8")}

    def extract(self):
        kind = self.headers.get("X-Lingo-Document", "")
        if self.headers.get_content_type() != "application/octet-stream" or kind not in ("pdf", "doc", "docx"):
            raise ApiError("DOC_FORMAT", "请选择 PDF、DOC 或 DOCX 文件", 415)
        if not self.server.document_slots.acquire(blocking=False):
            raise ApiError("BUSY", "文档正在排队处理，请稍后再试")
        try:
            payload = self.body_bytes(MAX_UPLOAD)
            return extract_document(kind, payload)
        finally:
            self.server.document_slots.release()

    def word(self):
        data = self.json_body(4_000_000)
        text = field(data.get("text"), 900_000, multiline=True)
        return export_word(text)

    def handle_request(self, method):
        try:
            self.check_host()
            if method == "GET" and self.path in FILES:
                file, mime = FILES[self.path]
                if self.path == "/":
                    self.profile()
                self.respond((ASSETS / file).read_bytes(), mime)
                return
            if method == "GET" and self.path == "/api/status":
                result = self.get_status()
            elif method == "GET" and self.path == "/api/history":
                result = self.get_history()
            elif method == "POST" and self.path == "/api/lookup":
                result = self.lookup(self.json_body())
            elif method == "POST" and self.path == "/api/translate":
                result = self.translate(self.json_body())
            elif method == "POST" and self.path == "/api/extract":
                result = self.extract()
            elif method == "POST" and self.path == "/api/word":
                self.respond(self.word(), DOCX_TYPE)
                return
            else:
                raise ApiError("ROUTE", "找不到该页面或接口", 404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ApiError, DocumentError) as exc:
            self.respond_json({"error": {"code": exc.code, "message": str(exc)}}, exc.status)
        except TimeoutError:
            self.respond_json({"error": {"code": "TIMEOUT", "message": "服务响应超时，请稍后再试"}}, 504)
        except OSError:
            self.respond_json({"error": {"code": "OFFLINE", "message": "无法连接本地服务，请确认后台已启动"}}, 503)
        except ValueError:
            self.respond_json({"error": {"code": "PROTOCOL", "message": "后台响应格式异常，请重试"}}, 502)
        else:
            self.respond_json(result)

    def do_GET(self):
        self.serve("GET")

    def do_POST(self):
        self.serve("POST")

    def serve(self, method):
        try:
            self.handle_request(method)
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    web_port, tcp_port = map(int, sys.argv[1:])
    with Site(web_port, tcp_port, os.environ.get("LINGO_WEB_BIND", "127.0.0.1")) as site:
        print(f"WEB http://127.0.0.1:{site.server_port}", flush=True)
        try:
            site.serve_forever()
        except KeyboardInterrupt:
            pass
