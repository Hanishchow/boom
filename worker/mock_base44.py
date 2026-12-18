"""Local stand-in for the four Base44 scan functions, for end-to-end tests on a PC or
on celureai before anything is deployed. Same request/response shapes and HMAC auth
as base44/functions/scan-claim and scan-result.

  python mock_base44.py --photos DIR [--port 8787]
      serves http://127.0.0.1:8787/functions/{name}
  python mock_base44.py --photos DIR --submit front.jpg [right.jpg left.jpg]
      queues one scan on a running mock (like the browser's submit-scan) and waits for the result

Only binds to 127.0.0.1. Set CELURE_WORKER_SECRET to the same value as the worker.
"""
import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from result_schema import validate  # noqa: E402

LOCK = threading.Lock()


class State:
    def __init__(self, photos, secret, port):
        self.photos = os.path.abspath(photos)
        self.secret = secret
        self.port = port
        self.jobs = []


def make_handler(state):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj=None, ctype="application/json", raw=None):
            body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
            self.send_response(code)
            if body:
                self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _signed(self, raw):
            ts = self.headers.get("X-Celure-Timestamp", "")
            sig = self.headers.get("X-Celure-Signature", "")
            if not ts or abs(time.time() * 1000 - float(ts)) > 60000:
                return False
            exp = hmac.new(state.secret.encode(), ("%s.%s" % (ts, raw)).encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(exp, sig)

        def do_GET(self):
            if self.path.startswith("/files/"):
                name = os.path.basename(unquote(self.path[len("/files/"):]))
                p = os.path.join(state.photos, name)
                if not os.path.isfile(p):
                    return self._send(404, {"error": "no file"})
                with open(p, "rb") as f:
                    return self._send(200, raw=f.read(), ctype=mimetypes.guess_type(p)[0] or "image/jpeg")
            if self.path.startswith("/status/"):
                sid = self.path[len("/status/"):]
                with LOCK:
                    j = next((j for j in state.jobs if j["scan_id"] == sid), None)
                return self._send(200 if j else 404, j)
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            name = self.path.rsplit("/", 1)[-1]
            if name == "submit-scan":  # local only, no auth (mimics the browser)
                body = json.loads(raw or "{}")
                job = {"scan_id": str(uuid.uuid4()), "status": "queued", "file_uris": body["file_uris"],
                       "context": body.get("context", {}), "attempts": 0}
                with LOCK:
                    state.jobs.append(job)
                return self._send(200, {"scan_id": job["scan_id"], "status": "queued"})
            if not self._signed(raw):
                return self._send(403, {"error": "Forbidden"})
            body = json.loads(raw or "{}")
            if name == "scan-claim":
                with LOCK:
                    job = next((j for j in state.jobs if j["status"] == "queued"), None)
                    if not job:
                        return self._send(204)
                    job.update(status="running", claim_token=str(uuid.uuid4()), worker_id=body.get("worker_id"),
                               attempts=job["attempts"] + 1)
                images = {a: "http://127.0.0.1:%d/files/%s" % (state.port, quote(u))
                          for a, u in job["file_uris"].items() if u}
                return self._send(200, {"scan_id": job["scan_id"], "claim_token": job["claim_token"],
                                        "context": job["context"], "images": images})
            if name == "scan-result":
                with LOCK:
                    job = next((j for j in state.jobs if j["scan_id"] == body.get("scan_id")), None)
                    if not job:
                        return self._send(404, {"error": "unknown scan"})
                    if job.get("claim_token") != body.get("claim_token") or job["status"] != "running":
                        return self._send(409, {"error": "stale claim"})
                    job["reader_meta"] = body.get("reader_meta")
                    if not body.get("ok"):
                        job.update(status="failed", error=body.get("error"))
                        return self._send(200, {"stored": False, "status": "failed"})
                    problem = validate(body.get("result"), job["scan_id"])
                    if problem:
                        job.update(status="failed", error="invalid_result: " + problem)
                        return self._send(422, {"error": problem})
                    job.update(status="done", result=body["result"], reader="agy")
                return self._send(200, {"stored": True, "status": "done"})
            return self._send(404, {"error": "unknown function"})

    return H


def serve(photos, port, secret):
    state = State(photos, secret, port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    return srv, state


def submit_and_wait(port, files, timeout):
    base = "http://127.0.0.1:%d" % port
    uris = dict(zip(("front", "right", "left"), files))
    req = urllib.request.Request(base + "/functions/submit-scan", method="POST",
                                 data=json.dumps({"file_uris": uris, "context": {"skin_concerns": ["acne"]}}).encode(),
                                 headers={"Content-Type": "application/json"})
    sid = json.loads(urllib.request.urlopen(req).read())["scan_id"]
    print("queued scan", sid)
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1)
        job = json.loads(urllib.request.urlopen(base + "/status/" + sid).read())
        if job["status"] in ("done", "failed"):
            print(json.dumps(job, indent=2))
            print("took %.1fs" % (time.time() - t0))
            return 0 if job["status"] == "done" else 1
    print("timed out waiting for the worker")
    return 2


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--photos", required=True)
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--submit", nargs="+")
    ap.add_argument("--timeout", type=int, default=180)
    a = ap.parse_args()
    if a.submit:
        sys.exit(submit_and_wait(a.port, a.submit, a.timeout))
    secret = os.environ.get("CELURE_WORKER_SECRET")
    if not secret:
        sys.exit("set CELURE_WORKER_SECRET")
    srv, _ = serve(a.photos, a.port, secret)
    print("mock Base44 on http://127.0.0.1:%d/functions/{name}" % a.port)
    srv.serve_forever()
