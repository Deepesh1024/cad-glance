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

from cadglance import dfm, estimate, library, rfq, shop, specs
from cadglance.core import read as read_drawing
from cadglance.model import KINDS, FixedClient, VLLMClient, _data_url

MAX_BYTES = 50 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
ALLOWED_EXTS = {".pdf", ".png", ".jpg", ".jpeg"}
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE_DIR, "index.html")


class CADGlanceServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, handler_class, client, endpoint, shop_path=None, library_dir=None):
        self.client = client
        self.endpoint = endpoint
        self.shop_path = shop_path
        self.library_dir = library_dir  # None: the parts library is off (use this for any shared, hosted copy)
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
        if path == "/shop":
            self._send_json(200, {"shop": shop.load(self.server.shop_path),
                                  "materials": list(shop.DEFAULT["materials"]),
                                  "treatments": list(shop.DEFAULT["outside_processing"]),
                                  "library": self.server.library_dir is not None})
            return
        self._send_text(404, "Not found")

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_JSON_BYTES:
            raise ValueError("Send a JSON body under 2 MB.")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("The JSON body must be an object.")
        return body

    def _analyze(self, body):
        answers = body.get("answers") if isinstance(body.get("answers"), dict) else {}
        settings = shop.load(self.server.shop_path, body.get("shop") if isinstance(body.get("shop"), dict) else None)
        found = rfq.read(body.get("rfq_text") or "") if (body.get("rfq_text") or "").strip() else None
        qty = body.get("quantities")
        if not qty and found and found.get("quantities"):
            qty = found["quantities"]
        if isinstance(qty, list):
            qty = [int(q) for q in qty if isinstance(q, (int, float)) and 0 < q < 10_000_000][:8] or None
        else:
            qty = None
        material = body.get("material") if body.get("material") in settings["materials"] else None
        tr = body.get("treatments")
        tr = [t for t in tr if t in settings["outside_processing"]] if isinstance(tr, list) else None
        if tr is None and found and found.get("treatments"):  # the RFQ's treatments are added to the drawing's
            title = answers.get("read_title") if isinstance(answers.get("read_title"), dict) else {}
            tr = sorted({t["value"] for t in found["treatments"]} | set(specs.treatments(title.get("finish"))))
        est = estimate.estimate(answers, settings, material=material, quantities=qty, treatments=tr)
        out = {"checks": dfm.check(answers, settings), "estimate": est, "quantities_from": "rfq" if (
            found and found.get("quantities") and not body.get("quantities")) else "settings"}
        if found is not None:
            out["rfq"] = {"found": found, "compare": rfq.compare(found, answers)}
        if self.server.library_dir is not None:
            out["similar"] = library.match(answers, path=self.server.library_dir)
        return out

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/analyze", "/library/save"):
            try:
                body = self._read_json()
            except (ValueError, UnicodeDecodeError) as e:
                self._send_text(400, f"Bad request: {e}")
                return
            if parsed.path == "/analyze":
                try:
                    self._send_json(200, self._analyze(body))
                except Exception as e:
                    self._send_text(500, f"Could not analyse: {e}")
                return
            if self.server.library_dir is None:
                self._send_text(403, "The parts library is off on this server.")
                return
            if not isinstance(body.get("answers"), dict):
                self._send_text(400, "Nothing to save: read a drawing first.")
                return
            thumb = body.get("thumbnail")
            thumb = thumb if isinstance(thumb, str) and thumb.startswith("data:image/") and len(thumb) < 400_000 else None
            pid = library.save(body.get("name"), body["answers"], thumbnail=thumb,
                               notes=str(body.get("notes") or "")[:2000] or None,
                               estimate=body.get("estimate") if isinstance(body.get("estimate"), dict) else None,
                               path=self.server.library_dir)
            self._send_json(200, {"id": pid})
            return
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
    p.add_argument("--shop", default=None, help="Shop settings JSON (rates and times); default ./shop.json if present")
    p.add_argument("--library", default="library", help="Folder for the local parts library (default ./library)")
    p.add_argument("--no-library", action="store_true", help="Turn the parts library off (for shared, hosted copies)")
    args = p.parse_args()

    if args.replies:
        with open(args.replies, "r", encoding="utf-8") as f:
            client = FixedClient(json.load(f))
    else:
        client = VLLMClient(endpoint=args.endpoint)

    srv = CADGlanceServer(("127.0.0.1", args.port), Handler, client, args.endpoint, shop_path=args.shop,
                          library_dir=None if args.no_library else args.library)
    print(f"CADGlance listening on http://127.0.0.1:{args.port}", file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
