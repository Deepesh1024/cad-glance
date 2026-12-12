"""CADGlance local demo server (Python standard library only)."""
import argparse
import http.client
import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cadglance.core import read as read_drawing
from cadglance.model import KINDS, FixedClient, VLLMClient, _data_url

MAX_BYTES = 50 * 1024 * 1024
ALLOWED_EXTS = {".pdf", ".png", ".jpg", ".jpeg"}
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE_DIR, "index.html")


class CADGlanceServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, handler_class, client, endpoint):
        self.client = client
        self.endpoint = endpoint
        super().__init__(server_address, handler_class)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        path = self.path.split("?", 1)[0]
        code = args[1] if len(args) > 1 else "-"
        print(f"{self.command} {path} -> {code}", file=sys.stderr, flush=True)

    def _send_text(self, code, text, content_type="text/plain; charset=utf-8"):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, code, obj):
        self._send_text(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            try:
                with open(INDEX_PATH, "rb") as f:
                    data = f.read()
            except OSError:
                self._send_text(404, "index.html not found")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        self._send_text(404, "Not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/read":
            self._send_text(404, "Not found")
            return

        params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        q = params.get("q", [""])[0].strip()
        if q not in KINDS:
            self._send_text(400, f"Unknown question {q!r}. Expected one of: {', '.join(KINDS)}.")
            return

        name = params.get("name", [""])[0].strip()
        ext = os.path.splitext(os.path.basename(name))[1].lower()
        if ext not in ALLOWED_EXTS:
            self._send_text(400, "Unsupported file type. Upload a PDF, PNG, or JPG.")
            return

        page_raw = params.get("page", ["1"])[0].strip()
        try:
            page = int(page_raw)
        except ValueError:
            self._send_text(400, "Page must be a positive integer.")
            return
        if page < 1:
            self._send_text(400, "Page must be a positive integer.")
            return

        check = params.get("check", ["1"])[0] == "1"
        want_image = params.get("image", ["0"])[0] == "1"

        cl_header = self.headers.get("Content-Length")
        if cl_header is None:
            self._send_text(400, "Empty request body. Select a drawing file.")
            return
        try:
            length = int(cl_header)
        except ValueError:
            self._send_text(400, "Invalid Content-Length header.")
            return
        if length <= 0:
            self._send_text(400, "Empty request body. Select a drawing file.")
            return
        if length > MAX_BYTES:
            self._send_text(400, "File is larger than 50 MB.")
            return

        body = self.rfile.read(length)
        if not body:
            self._send_text(400, "Empty request body. Select a drawing file.")
            return
        if len(body) > MAX_BYTES:
            self._send_text(400, "File is larger than 50 MB.")
            return

        with tempfile.TemporaryDirectory() as tmp:
            fpath = os.path.join(tmp, f"drawing{ext}")
            with open(fpath, "wb") as f:
                f.write(body)
            try:
                report, sheet = read_drawing(fpath, self.server.client, [q], page=page, snap=check)
            except urllib.error.HTTPError as e:
                self._send_text(502, f"Model server error ({e.code}): {e.reason}")
                return
            except (urllib.error.URLError, ConnectionError, TimeoutError, http.client.HTTPException):
                self._send_text(
                    502,
                    f"Can't reach the model at {self.server.endpoint}. Is vLLM running and the SSH tunnel open?",
                )
                return
            except (ValueError, OSError, RuntimeError) as e:
                self._send_text(400, f"Could not read drawing: {e}")
                return
            except Exception as e:
                self._send_text(500, f"Unexpected error: {e}")
                return

        d = report["details"][q]
        payload = {
            "question": q,
            "text_source": report["text_source"],
            "checked": report["snapped"],
            "pages": report["pages"],
            "seconds": d["seconds"],
            "answer": d["answer"],
            "model_answer": d["model_answer"],
            "items": d["items"],
            "missed": d["missed"],
            "raw": d["raw"],
        }
        if "error" in d:
            payload["error"] = d["error"]
        if want_image:
            payload["image"] = _data_url(sheet.image)
        self._send_json(200, payload)


def main():
    p = argparse.ArgumentParser(description="CADGlance demo server")
    p.add_argument("--endpoint", default="http://127.0.0.1:8001/v1", help="OpenAI-compatible vLLM endpoint")
    p.add_argument("--port", type=int, default=7860, help="Local port to bind on 127.0.0.1")
    p.add_argument("--replies", default=None, help="Path to saved replies JSON for offline testing")
    args = p.parse_args()

    if args.replies:
        with open(args.replies, "r", encoding="utf-8") as f:
            client = FixedClient(json.load(f))
    else:
        client = VLLMClient(endpoint=args.endpoint)

    srv = CADGlanceServer(("127.0.0.1", args.port), Handler, client, args.endpoint)
    print(f"CADGlance listening on http://127.0.0.1:{args.port}", file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
