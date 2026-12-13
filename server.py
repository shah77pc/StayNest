import os
import sys
import json
import traceback
import urllib.parse
import http.cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db  # noqa: E402
import auth  # noqa: E402
import api  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.realpath(os.path.join(ROOT, "static"))

MAX_BODY = 1_000_000

SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"),
    (
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' https: data:; style-src 'self'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'",
    ),
)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def _split_path(path):
    return [seg for seg in path.split("/") if seg != ""]


def _match(pattern, segments):
    """Return params dict if pattern matches segments, else None."""
    pat_segs = _split_path(pattern)
    if len(pat_segs) != len(segments):
        return None
    params = {}
    for p, s in zip(pat_segs, segments):
        if p.startswith("{") and p.endswith("}"):
            if not (s.isascii() and s.isdigit()):
                return None
            params[p[1:-1]] = s
        elif p != s:
            return None
    return params


class Handler(BaseHTTPRequestHandler):
    server_version = "StayNest/1.0"
    sys_version = ""

    # ---------- logging ----------
    def log_message(self, format, *args):
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    # ---------- response helpers ----------
    def _send_security_headers(self):
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)

    def _send_json(self, status, data, set_cookie=None):
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        if set_cookie is not None:
            if set_cookie:
                cookie = (
                    f"{auth.COOKIE_NAME}={set_cookie}; HttpOnly; SameSite=Lax; "
                    f"Path=/; Max-Age=1209600"
                )
            else:
                cookie = f"{auth.COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
            self.send_header("Set-Cookie", cookie)
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(payload)

    def _send_text(self, status, text):
        payload = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(payload)

    def _send_file(self, full):
        ext = os.path.splitext(full)[1].lower()
        ctype = CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            with open(full, "rb") as f:
                payload = f.read()
        except OSError:
            self._send_text(404, "Not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(payload)

    # ---------- method entry points ----------
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method):
        raw_path = self.path
        path, _, query_string = raw_path.partition("?")
        path = path.split("#", 1)[0]
        try:
            if path == "/api" or path.startswith("/api/"):
                self._handle_api(method, path, query_string)
            elif method == "GET":
                self._handle_static(path)
            else:
                self.close_connection = True
                self._send_text(404, "Not found")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    # ---------- static ----------
    def _handle_static(self, path):
        if path in ("/", "/index.html"):
            full = os.path.join(STATIC_DIR, "index.html")
            if os.path.isfile(full):
                self._send_file(full)
            else:
                self._send_text(404, "Not found")
            return
        if path.startswith("/static/"):
            rel = urllib.parse.unquote(path[len("/static/"):])
            try:
                if "\x00" in rel:
                    raise ValueError("null byte")
                full = os.path.realpath(os.path.join(STATIC_DIR, rel))
                ok = full.startswith(STATIC_DIR + os.sep) and os.path.isfile(full)
            except (ValueError, OSError):
                ok = False
            if ok:
                self._send_file(full)
            else:
                self._send_text(404, "Not found")
            return
        self._send_text(404, "Not found")

    # ---------- API ----------
    def _read_body(self):
        """Return (body_dict, error_tuple_or_None)."""
        length_header = self.headers.get("Content-Length")
        if length_header is None or length_header.strip() == "":
            return {}, None
        try:
            length = int(length_header.strip())
        except ValueError:
            self.close_connection = True
            return None, (400, "Invalid Content-Length")
        if length < 0:
            self.close_connection = True
            return None, (400, "Invalid Content-Length")
        if length > MAX_BODY:
            self.close_connection = True
            return None, (413, "Request body too large")
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        if len(raw) < length:
            self.close_connection = True
            return None, (400, "Invalid JSON body")
        if not raw.strip():
            return {}, None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None, (400, "Invalid JSON body")
        if not isinstance(data, dict):
            return None, (400, "Invalid JSON body")
        return data, None

    def _get_token(self):
        header = self.headers.get("Cookie")
        if not header:
            return None
        try:
            cookie = http.cookies.SimpleCookie()
            cookie.load(header)
        except http.cookies.CookieError:
            return None
        morsel = cookie.get(auth.COOKIE_NAME)
        if morsel is None:
            return None
        return morsel.value or None

    def _handle_api(self, method, path, query_string):
        segments = _split_path(path)
        handler = None
        params = None
        path_matched = False
        for r_method, pattern, r_handler in api.ROUTES:
            p = _match(pattern, segments)
            if p is None:
                continue
            path_matched = True
            if r_method == method:
                handler = r_handler
                params = p
                break

        if handler is None:
            self.close_connection = True
            if path_matched:
                self._send_json(405, {"error": "Method not allowed"})
            else:
                self._send_json(404, {"error": "Not found"})
            return

        body = {}
        if method in ("POST", "PATCH", "DELETE"):
            ctype = self.headers.get("Content-Type", "") or ""
            if not ctype.strip().lower().startswith("application/json"):
                self.close_connection = True
                self._send_json(415, {"error": "Content-Type must be application/json"})
                return
            body, err = self._read_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]})
                return

        try:
            parsed = urllib.parse.parse_qs(query_string)
        except ValueError:
            parsed = {}
        query = {k: v[0] for k, v in parsed.items() if v}

        conn = None
        try:
            conn = db.connect(self.server.db_path)
            token = self._get_token()
            user = auth.get_session_user(conn, token)
            ctx = api.Ctx(
                conn=conn,
                user=user,
                params=params,
                query=query,
                body=body,
                token=token,
                ip=self.client_address[0],
            )
            resp = handler(ctx)
            self._send_json(resp.status, resp.data, resp.set_cookie)
        except api.ApiError as e:
            self._send_json(e.status, {"error": e.message})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            raise
        except Exception:
            traceback.print_exc(file=sys.stderr)
            try:
                self._send_json(500, {"error": "Internal server error"})
            except Exception:
                pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def make_server(db_path: str, port: int = 8000, host: str = "127.0.0.1", verbose: bool = False) -> ThreadingHTTPServer:
    db.init_db(db_path)
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    srv.db_path = db_path
    srv.verbose = verbose
    return srv


def main():
    db_path = os.environ.get("STAYNEST_DB") or os.path.join(ROOT, "staynest.db")
    port = int(os.environ.get("STAYNEST_PORT") or 8000)
    srv = make_server(db_path, port, verbose=True)
    print(f"StayNest running at http://127.0.0.1:{port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()
        sys.exit(0)


if __name__ == "__main__":
    main()
