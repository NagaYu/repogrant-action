"""A fake Polar server on 127.0.0.1 and its recorded responses (test material only; never shipped).

The shapes follow FlagParity's T-4 / T-5 fixtures (../FlagBound/action/tests/test_t4.py and licence_harness.py at
commit 5a4903f): recorded responses (the documented 200 ValidatedLicenseKey body, the documented 404
ResourceNotFound body, 4xx / 5xx / 429 bodies), redirects (3xx with a Location to a second fake server) and
transport failures (hang, slow drip, connection closed, garbage status line, truncated body, oversized body). They
were written for these tests from the shapes FlagParity recorded from Polar's API reference (read 2026-11-27); no
response was taken from the real Polar API (T-10 does that).

Two ways to answer:
  * `scenario`: a callable(handler) that writes the response (unit tests of the adapter, one request at a time);
  * `behaviours[key]`: chosen by the key received (Action runs, many keys at once):
      ("200", expires_at) | ("404",) | ("status", code) | ("429", retry_after | None) | ("rate", per_second, expires_at)
      | ("lockout", seconds): Polar's measured 429 (FlagParity BZ-12, sandbox 2026-11-30): an empty body and a
        Retry-After counting down from `seconds` from the first request for that key (RepoGrant BR-52)
  * `registry` (T-11; None by default, so the two ways above are unchanged): {key: (organization_id, benefit_id)} or
    (organization_id, benefit_id, benefit_id_in_the_200_body). Polar's documented lookup (Gate 0 §1.2 VK): a key is
    found only within the organisation sent and only for the benefit sent; otherwise the documented 404. A found
    key is then answered by `behaviours[key]` (default: the 404), its 200 body carrying the key's own identifiers.
The server keeps what it received in memory only and logs nothing.
"""
import email.utils
import json
import os
import secrets
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PATH = "/v1/customer-portal/license-keys/validate"
SENTINEL = os.environ.get("REPOGRANT_TEST_KEY_SENTINEL") or ("rgk_sentinel_" + secrets.token_hex(20))
ORG = "3c9e1f2a-7b4d-4e6f-a1c2-5d8e9f0a1b2c"        # test identifiers (RepoGrant's own are set by T-11)
BENEFIT = "6e2d4c8a-1f3b-4a5c-9d7e-2b4f6a8c0e1d"
OTHER_BENEFIT = "0b1c2d3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e"
EMAIL = "customer-pii@example.com"   # in the fake 200 body; must never come back out
CUSTOMER_NAME = "Customer Name"
FAR_EXPIRY = "2027-11-27T00:00:00Z"
NOT_FOUND = {"error": "ResourceNotFound", "detail": "License key not found."}
_lock = threading.Lock()
RELEASE = [threading.Event()]


def key(name):
    return "%s-%s" % (SENTINEL, name)


def granted(k, expires_at="2027-11-27T09:30:00.123456Z", **over):
    """The documented 200 body: it echoes the key and carries customer data, as the real one does."""
    doc = {"id": "5d1c0f9e-2a3b-4c5d-8e7f-0a1b2c3d4e5f", "created_at": "2026-11-27T00:00:00.000000Z",
           "modified_at": None, "organization_id": ORG, "customer_id": "7e6d5c4b-3a2f-4e1d-9c0b-a1b2c3d4e5f6",
           "customer": {"id": "7e6d5c4b-3a2f-4e1d-9c0b-a1b2c3d4e5f6", "email": EMAIL, "name": CUSTOMER_NAME,
                        "billing_address": {"country": "JP"}, "metadata": {}},
           "user_id": "7e6d5c4b-3a2f-4e1d-9c0b-a1b2c3d4e5f6", "user": {"email": EMAIL},
           "member_id": None, "member": None, "benefit_id": BENEFIT, "key": k, "display_key": "****-" + k[-6:],
           "status": "granted", "limit_activations": None, "usage": 0, "limit_usage": None, "validations": 3,
           "last_validated_at": "2026-11-26T12:00:00.000000Z", "expires_at": expires_at}
    doc.update(over)
    return doc


def without(doc, name):
    d = dict(doc)
    del d[name]
    return d


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):  # no reverse lookup of the host name (FlagParity measured 35 s on one macOS build)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class FakePolar(object):
    def __init__(self):
        fake = self
        self.requests = []
        self.behaviours = {}
        self.window = []
        self.scenario = None
        self.registry = None
        self.lockouts = {}        # for ("lockout", s): key -> monotonic time of its first request

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # the default writes request lines to stderr
                pass

            def _any(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                rec = {"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in
                                                                              self.headers.items()},
                       "body": body, "t": time.monotonic(), "status": None}
                with _lock:
                    fake.requests.append(rec)
                if fake.scenario is not None:
                    fake.scenario(self)
                else:
                    fake.by_key(self, rec)

            do_POST = do_GET = do_PUT = _any

        self.server = _Server(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # -- by key (Action runs) --------------------------------------------------------------------------------------
    def by_key(self, h, rec):
        try:
            body = json.loads(rec["body"].decode("utf-8"))
        except ValueError:
            body = {}
        if self.registry is not None:
            status, doc, headers = self.by_registry(h, rec, body)
            rec["status"] = status
            send(h, status, doc, headers)
            return
        if h.path != PATH or not isinstance(body, dict) or set(body) != {"key", "organization_id", "benefit_id"} \
                or body.get("organization_id") != ORG or body.get("benefit_id") != BENEFIT:
            status, doc, headers = 422, {"detail": [{"loc": ["body"], "msg": "bad request", "type": "value_error"}]}, []
        else:
            rec["key"] = body["key"]
            status, doc, headers = self.answer(body["key"])
        rec["status"] = status
        send(h, status, doc, headers)

    def by_registry(self, h, rec, body):
        bad = (422, {"detail": [{"loc": ["body"], "msg": "bad request", "type": "value_error"}]}, [])
        if h.path != PATH or not isinstance(body, dict) or set(body) != {"key", "organization_id", "benefit_id"} \
                or not all(isinstance(body[n], str) for n in body):
            return bad
        k = rec["key"] = body["key"]
        rec["sent"] = {"organization_id": body["organization_id"], "benefit_id": body["benefit_id"]}
        entry = self.registry.get(k)
        if entry is None or (entry[0], entry[1]) != (body["organization_id"], body["benefit_id"]):
            return 404, NOT_FOUND, []
        status, doc, headers = self.answer(k)
        if status == 200 and isinstance(doc, dict):
            doc = dict(doc, organization_id=entry[0], benefit_id=entry[2] if len(entry) > 2 else entry[1])
        return status, doc, headers

    def answer(self, k):
        b = self.behaviours.get(k, ("404",))
        if b[0] == "200":
            return 200, granted(k, b[1]), []
        if b[0] == "404":
            return 404, NOT_FOUND, []
        if b[0] == "status":
            return b[1], {"detail": "x"}, []
        if b[0] == "429":
            return 429, {"detail": "Too Many Requests"}, ([("Retry-After", str(b[1]))] if b[1] is not None else [])
        if b[0] == "lockout":
            with _lock:
                start = self.lockouts.setdefault(k, time.monotonic())
            left = max(0, int(round(b[1] - (time.monotonic() - start))))
            return 429, b"", [("Retry-After", str(left))]
        if b[0] == "rate":  # 429 + Retry-After: 1 above `per_second` requests in the last second
            t = time.monotonic()
            with _lock:
                self.window = [x for x in self.window if t - x < 1.0]
                over = len(self.window) >= b[1]
                if not over:
                    self.window.append(t)
            if over:
                return 429, {"detail": "Too Many Requests"}, [("Retry-After", "1")]
            return 200, granted(k, b[2]), []
        raise AssertionError("unknown behaviour")

    def count(self, k):
        with _lock:
            return sum(1 for r in self.requests if r.get("key") == k)

    def statuses(self, k):
        with _lock:
            return [r["status"] for r in self.requests if r.get("key") == k]


# ------------------------------------------------------------------------------------------ response writers
def send(h, status, body=b"", headers=(), auto=True):
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    if auto:
        h.send_response(status)
    else:
        h.send_response_only(status)
    hs = dict(headers)
    hs.setdefault("Content-Type", "application/json")
    hs.setdefault("Content-Length", str(len(body)))
    for k, v in hs.items():
        h.send_header(k, v)
    h.end_headers()
    h.wfile.write(body)


def json_resp(status, doc, headers=()):
    return lambda h: send(h, status, doc, headers)


def raw_resp(status, data, ctype="application/json", headers=()):
    return lambda h: send(h, status, data, dict(headers, **{"Content-Type": ctype}))


def truncated(k):
    def w(h):
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", "600")
        h.end_headers()
        h.wfile.write(json.dumps(granted(k)).encode()[:40])
        h.wfile.flush()
        h.close_connection = True
    return w


def too_large(max_bytes):
    return lambda h: send(h, 200, b"{" + b" " * max_bytes + b"}")


def hang(h):
    RELEASE[0].wait(8)


def slow_drip(h):
    h.wfile.write(b"HTTP/1.1 200 OK\r\n")
    h.wfile.flush()
    end = time.monotonic() + 6
    while time.monotonic() < end and not RELEASE[0].is_set():
        try:
            h.wfile.write(b"X-Pad: a\r\n")
            h.wfile.flush()
        except OSError:
            return
        time.sleep(0.2)


def close_silently(h):
    h.close_connection = True


def garbage_status(h):
    h.wfile.write(b"HELLO WORLD\r\n\r\n")
    h.close_connection = True


def retry_after_date(h):
    now = time.time()
    send(h, 429, {"detail": "rate limited"}, auto=False,
         headers={"Date": email.utils.formatdate(now, usegmt=True),
                  "Retry-After": email.utils.formatdate(now + 3, usegmt=True)})


def redirect_to(target_base, code):
    return lambda h: send(h, code, b"", {"Location": target_base + PATH})
