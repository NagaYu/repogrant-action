"""T-10 (early technical checks, Part 2): measure Polar's validate endpoint in the SANDBOX against RepoGrant's own
wiring. Not a unit test (the name is not test_*.py, so unittest does not collect it); tests/test_t10_tool.py runs it
against the fake server. Same pattern as FlagParity's action/tests/t8_sandbox_measure.py (BZ-12), cut down to the
four cases RepoGrant needs: the rate-limit unit (U-1) was measured there and is per IP.

  # once: copy the owner's sandbox objects from FlagParity's T-8 file (refuses placeholders, never overwrites)
  python3.12 action/tests/t10_sandbox_measure.py --init-fixture
  # the measurement (HTTPS to https://sandbox-api.polar.sh only; never production)
  python3.12 action/tests/t10_sandbox_measure.py --out t10-sandbox.json

The fixture file lives OUTSIDE the repository (default ~/.repogrant-t10/sandbox.json, owner-only) and is never copied
into it. It holds the owner's sandbox objects (the same as FlagParity's ~/.flagparity-t8/sandbox.json):

  {"org_a": "<uuid>", "benefit_a1": "<uuid>", "key_a1": "<key issued under org_a / benefit_a1>",
   "benefit_a2": "<uuid>", "key_a2": "<key issued under org_a / benefit_a2>",
   "org_b": "<uuid>", "benefit_b": "<uuid>", "key_b": "<key issued under org_b / benefit_b>"}

Cases (the request always carries org_a / benefit_a1, as the Action would with those identifiers built in):
  a  key_a1           valid key for the organisation and benefit                model: 200
  b  key_b            key issued under another organisation                      model: 404 ResourceNotFound
  c  key_a2           key issued under the same organisation, another benefit    model: 404 ResourceNotFound
  d  a made-up key    unknown key                                                model: 404 ResourceNotFound
Controls (raw only; they show that the b / c keys are good keys in their own scope, so a 404 in b / c is the scope):
  b-own  key_b  with org_b / benefit_b          c-own  key_a2 with org_a / benefit_a2

For every case it records: (1) the raw response (status, header names, a few header values, the body's shape, the
error body, chosen 200 values; elapsed ms), (2) the shipped adapter's classification, run in a subprocess from a copy
of action/ whose wrapper/licence_config.py alone is replaced (polar.SANDBOX and the fixture's org_a / benefit_a1; the
licence_harness test-copy mechanism, checked on every run with copy_differences), (3) the whole Action's state on that
copy (tests/run_local.py, a fresh cache each time, so every run asks), and (4) the model: what tests/polar_fake.py in
`registry` mode (Polar's documented lookup, the fake the T-11 tests use) answers for the same request, and how the
adapter classifies that. `comparison` says whether (1)/(2) agree with (4). The adapter's classification is never
changed by this tool; a disagreement is for the owner to decide.

Keys are never written out: only a 12-hex-digit hash (sha256 over provider, organisation and key, as the Action's
cache key), the text before the first "-" and the length. Any key in a response body is replaced by <KEY:label>
before it is kept, and the output is checked to contain no key before it is written. Requests are spaced at least
GAP_S apart (Polar locks an IP out for about 60 s after a 4th request within about 1 s; FlagParity BZ-12).
"""
import argparse
import datetime as _dt
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS)
import licence_harness as H  # noqa: E402
import polar_fake as F  # noqa: E402
import run_local  # noqa: E402
import trees  # noqa: E402
from wrapper import polar  # noqa: E402

REPO = os.path.dirname(H.ACTION)
DEFAULT_FIXTURE = os.path.expanduser("~/.repogrant-t10/sandbox.json")
FLAGPARITY_FIXTURE = os.path.expanduser("~/.flagparity-t8/sandbox.json")
IDS = ("org_a", "benefit_a1", "benefit_a2", "org_b", "benefit_b")
KEYS = ("key_a1", "key_a2", "key_b")
FIELDS = IDS + KEYS
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
HEADER_VALUES = re.compile(r"(ratelimit|rate-limit|retry-after|content-type|^server$|^x-polar-sandbox$)", re.I)
GAP_S = 0.7
MODEL = {"a": 200, "b": 404, "c": 404, "d": 404}


class FixtureError(SystemExit):
    pass


# ---------------------------------------------------------------------------------------------- fixture
def check_fixture(fx):
    """The fixture holds real values: the five ids are UUIDs, the three keys are distinct non-blank strings with no
    whitespace (the template's placeholders are not UUIDs). Returns the problems (field names only, never values)."""
    problems = []
    if not isinstance(fx, dict):
        return ["not a JSON object"]
    for k in IDS:
        if not isinstance(fx.get(k), str) or not UUID.match(fx[k]):
            problems.append("%s: not a UUID" % k)
    for k in KEYS:
        v = fx.get(k)
        if not isinstance(v, str) or not v.strip() or re.search(r"\s", v) or re.match(r"(?i)paste|<|\[", v):
            problems.append("%s: missing or not a key" % k)
    keys = [fx.get(k) for k in KEYS if isinstance(fx.get(k), str)]
    if len(set(keys)) != len(keys):
        problems.append("keys: not distinct")
    return problems


def _outside_repo(path):
    p = os.path.realpath(path)
    return not (p == REPO or p.startswith(REPO + os.sep))


def load_fixture(path):
    if not _outside_repo(path):
        raise FixtureError("the fixture file must live outside the repository")
    if not os.path.isfile(path):
        raise FixtureError("fixture not found: %s (run --init-fixture once FlagParity's file is filled)" % path)
    if os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise FixtureError("fixture is readable by others: chmod 600 %s" % path)
    with open(path, encoding="utf-8") as fh:
        fx = json.load(fh)
    problems = check_fixture(fx)
    if problems:
        raise FixtureError("fixture not filled (%s): %s" % (path, "; ".join(problems)))
    return fx


def init_fixture(src=FLAGPARITY_FIXTURE, dst=DEFAULT_FIXTURE):
    """Copy the eight values from FlagParity's T-8 file to RepoGrant's, once: refuses placeholders and never
    overwrites. The directory is 0700 and the file 0600. Prints nothing of the values."""
    if not _outside_repo(dst):
        raise FixtureError("the fixture file must live outside the repository")
    if os.path.exists(dst):
        raise FixtureError("%s exists already; not overwritten" % dst)
    with open(src, encoding="utf-8") as fh:
        fx = json.load(fh)
    problems = check_fixture(fx)
    if problems:
        raise FixtureError("source not filled (%s): %s" % (src, "; ".join(problems)))
    d = os.path.dirname(dst)
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({k: fx[k] for k in FIELDS}, fh, indent=1)
        fh.write("\n")
    return dst


# ---------------------------------------------------------------------------------------------- redaction
class Redactor(object):
    def __init__(self):
        self.keys = {}  # key value -> label

    def add(self, value, label):
        self.keys[value] = label

    def text(self, s):
        for v, label in sorted(self.keys.items(), key=lambda kv: -len(kv[0])):
            s = s.replace(v, "<KEY:%s>" % label)
        return s

    def check(self, s):
        for v in self.keys:
            if v in s:
                raise SystemExit("refusing to write output: a key value would be written")


def key_ref(org, key):
    h = hashlib.sha256("\0".join(("polar", org, key)).encode("utf-8")).hexdigest()[:12]
    prefix = key.split("-", 1)[0] if "-" in key else ""
    return {"sha256_12": h, "prefix": prefix if len(prefix) <= 16 else prefix[:4] + "...", "length": len(key)}


def shape(v):
    if isinstance(v, dict):
        return {k: shape(x) for k, x in v.items()}
    if isinstance(v, list):
        return [shape(v[0])] if v else []
    if v is None:
        return "null"
    return type(v).__name__


# ---------------------------------------------------------------------------------------------- requests
class Pacer(object):
    """Every request to the measured endpoint (raw, adapter probe, Action run) waits until GAP_S after the last."""

    def __init__(self, gap):
        self.gap, self.last = gap, None

    def wait(self):
        if self.last is not None:
            time.sleep(max(0.0, self.last + self.gap - time.monotonic()))

    def done(self):
        self.last = time.monotonic()


def raw_post(base_url, body, timeout=15.0):
    """One POST to <base_url>/v1/customer-portal/license-keys/validate, made like the adapter (path and headers)."""
    u = urllib.parse.urlsplit(base_url)
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    if u.scheme == "https":
        conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=timeout,
                                           context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    t0 = time.monotonic()
    try:
        conn.request("POST", polar.PATH, body=data, headers={"Content-Type": "application/json",
                                                            "Accept": "application/json",
                                                            "User-Agent": polar.USER_AGENT})
        resp = conn.getresponse()
        raw = resp.read(polar.MAX_BODY_BYTES + 1)
        return {"status": resp.status, "headers": resp.getheaders(), "body": raw,
                "elapsed_ms": round((time.monotonic() - t0) * 1000)}
    finally:
        conn.close()


def describe(resp, red, requested):
    """The kept part of a response: status, header names (values for a few), body shape, chosen values."""
    out = {"status": resp["status"], "elapsed_ms": resp["elapsed_ms"],
           "header_names": sorted({k.lower() for k, _ in resp["headers"]}),
           "header_values": {k.lower(): v for k, v in resp["headers"] if HEADER_VALUES.search(k)}}
    text = red.text(resp["body"].decode("utf-8", "replace"))
    try:
        doc = json.loads(text)
    except ValueError:
        out["body"] = {"json": False, "bytes": len(resp["body"]), "head": text[:200]}
        return out
    out["body_shape"] = shape(doc)
    if resp["status"] == 200 and isinstance(doc, dict):
        out["values"] = {
            "status": doc.get("status"),
            "organization_id_is_requested": doc.get("organization_id") == requested.get("organization_id"),
            "benefit_id_is_requested": doc.get("benefit_id") == requested.get("benefit_id"),
            "key_echoed": doc["key"].startswith("<KEY:") if isinstance(doc.get("key"), str) else None,
            "display_key_form": re.sub(r"[A-Za-z0-9]", "x", doc["display_key"]) if isinstance(
                doc.get("display_key"), str) else doc.get("display_key"),
            "expires_at": doc.get("expires_at"), "limit_activations": doc.get("limit_activations"),
            "customer_fields": sorted(doc["customer"]) if isinstance(doc.get("customer"), dict) else None,
        }
    else:
        out["body"] = doc  # error bodies; any key in them is already <KEY:...>
    return out


def classify(resp, benefit):
    """How the shipped adapter classifies this exact response (its static _classify, in this process)."""
    headers = {k.lower(): v for k, v in resp["headers"] if k.lower() in ("retry-after", "date")}  # as polar._http
    body = resp["body"] if len(resp["body"]) <= polar.MAX_BODY_BYTES else None
    r = polar.PolarAdapter._classify((resp["status"], headers, body), benefit)
    return {"outcome": r.outcome, "detail": r.detail}


# ---------------------------------------------------------------------------------------------- copy, adapter, Action
def make_copy(base_url, org, benefit):
    """licence_harness's test-copy mechanism: action/ with wrapper/licence_config.py alone replaced."""
    parent = tempfile.mkdtemp(prefix="rg-t10-copy-")
    dst = os.path.join(parent, "action")
    shutil.copytree(H.ACTION, dst, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    with open(os.path.join(dst, H.CONFIG_NAME), "w", encoding="utf-8") as fh:
        fh.write(H.TEST_CONFIG % (base_url, org, benefit))
    diffs = H.copy_differences(dst)
    if diffs != [H.CONFIG_NAME]:
        shutil.rmtree(parent, ignore_errors=True)
        raise SystemExit("the copy differs from action/ in more than licence_config.py: %r" % diffs)
    return parent, dst


ADAPTER_PROBE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from wrapper import licence_config, licence_verify as LV
req = json.loads(sys.stdin.read())
r = licence_config.adapter().validate(LV.Request(req["key"], licence_config.provider_ref(), 10.0))
print(json.dumps({"base_url": licence_config.BASE_URL, "outcome": r.outcome, "detail": r.detail}))
'''


def adapter_on_copy(copy, py, key):
    t0 = time.monotonic()
    p = subprocess.run([py, "-E", "-s", "-c", ADAPTER_PROBE, copy], input=json.dumps({"key": key}),
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return {"error": "probe exited %d" % p.returncode}
    out = json.loads(p.stdout)
    out["elapsed_ms"] = round((time.monotonic() - t0) * 1000)
    return out


def action_on_copy(copy, py, ws, key, red):
    t0 = time.monotonic()
    rep = run_local.run(ws, py, {}, action_dir=copy, licence_key=key)
    o = rep["outputs"]
    return {"licence-state": o.get("licence-state"), "exit_code": rep["exit_code"],
            "paid_outputs": {k: bool(o.get(k)) for k in ("report-path", "sarif-path", "junit-path", "gate")},
            "finding-count": o.get("finding-count"),
            "licence_notes": [red.text(a["message"]) for a in rep["annotations"]
                              if a["level"] in ("warning", "error") and "licen" in a["message"].lower()],
            "wall_s": round(time.monotonic() - t0, 2)}


# ---------------------------------------------------------------------------------------------- the model
class Model(object):
    """tests/polar_fake.py in registry mode, holding the fixture's three issued keys (each answered 200 in its own
    organisation and benefit, the documented 404 anywhere else). Local only."""

    def __init__(self, fx):
        self.fake = F.FakePolar()
        self.fake.registry = {fx["key_a1"]: (fx["org_a"], fx["benefit_a1"]),
                              fx["key_a2"]: (fx["org_a"], fx["benefit_a2"]),
                              fx["key_b"]: (fx["org_b"], fx["benefit_b"])}
        for k in KEYS:
            self.fake.behaviours[fx[k]] = ("200", F.FAR_EXPIRY)

    def answer(self, body, red):
        resp = raw_post(self.fake.base, body)
        d = describe(resp, red, body)
        d.pop("elapsed_ms")
        d.pop("header_values")
        d.pop("header_names")
        d["classified"] = classify(resp, body["benefit_id"])
        return d

    def close(self):
        self.fake.close()


def compare(measured, adapter, model):
    out = {"status": measured["status"] == model["status"],
           "adapter_outcome": adapter.get("outcome") == model["classified"]["outcome"]}
    if model["status"] != 200:
        mb, rb = model.get("body") or {}, measured.get("body") or {}
        out["error_field"] = isinstance(rb, dict) and rb.get("error") == mb.get("error")
        out["detail_text_equal"] = isinstance(rb, dict) and rb.get("detail") == mb.get("detail")
    else:
        out["body_shape_keys_equal"] = sorted(measured.get("body_shape") or {}) == sorted(model.get("body_shape") or {})
    out["agrees"] = out["status"] and out["adapter_outcome"]
    return out


# ---------------------------------------------------------------------------------------------- measurement
def measure(fx, base_url=polar.SANDBOX, py=None, gap=GAP_S):
    """The four cases and the two controls. base_url is polar.SANDBOX (the CLI allows nothing else); the tests pass
    a fake server on 127.0.0.1. Production is refused."""
    if base_url.rstrip("/") == polar.PRODUCTION:
        raise SystemExit("refusing to measure against Polar production")
    u = urllib.parse.urlsplit(base_url)
    if base_url != polar.SANDBOX and not (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
        raise SystemExit("base_url must be the Polar sandbox or a fake server on loopback")
    problems = check_fixture(fx)
    if problems:
        raise FixtureError("fixture not filled: %s" % "; ".join(problems))
    py = py or os.environ.get("REPOGRANT_TEST_PYTHON") or shutil.which("python3.12") or sys.executable
    red = Redactor()
    for k in KEYS:
        red.add(fx[k], k)
    unknown = "rg-t10-unknown-" + secrets.token_hex(16)
    red.add(unknown, "unknown")
    A = {"organization_id": fx["org_a"], "benefit_id": fx["benefit_a1"]}
    cases = [
        ("a", "valid key, same organisation and benefit", fx["key_a1"], A, True),
        ("b", "key of another organisation", fx["key_b"], A, True),
        ("c", "same organisation, another benefit", fx["key_a2"], A, True),
        ("d", "unknown key (made up here)", unknown, A, True),
        ("b-own", "control: key_b in its own scope", fx["key_b"],
         {"organization_id": fx["org_b"], "benefit_id": fx["benefit_b"]}, False),
        ("c-own", "control: key_a2 in its own scope", fx["key_a2"],
         {"organization_id": fx["org_a"], "benefit_id": fx["benefit_a2"]}, False),
    ]
    pacer, model = Pacer(gap), Model(fx)
    parent, copy = make_copy(base_url, fx["org_a"], fx["benefit_a1"])
    ws_parent = tempfile.mkdtemp(prefix="rg-t10-ws-")
    ws = trees.write(ws_parent, trees.DEMO)
    result = {"measured_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "endpoint": base_url + polar.PATH, "python": py, "gap_s": gap,
              "identifiers": {k: fx[k] for k in IDS},
              "keys": {"key_a1": key_ref(fx["org_a"], fx["key_a1"]), "key_a2": key_ref(fx["org_a"], fx["key_a2"]),
                       "key_b": key_ref(fx["org_b"], fx["key_b"]), "unknown": {"form": "rg-t10-unknown-<32 hex>"}},
              "copy_differs_in": H.copy_differences(copy), "model": {k: MODEL[k] for k in "abcd"}, "cases": {}}
    try:
        for cid, what, key, scope, full in cases:
            body = dict(scope, key=key)
            pacer.wait()
            resp = raw_post(base_url, body)
            pacer.done()
            row = {"what": what, "request_scope": dict(scope), "measured": describe(resp, red, body),
                   "adapter_on_this_response": classify(resp, scope["benefit_id"]),
                   "modelled": model.answer(body, red)}
            if full:
                pacer.wait()
                row["adapter_on_sandbox_copy"] = adapter_on_copy(copy, py, key)
                pacer.done()
                pacer.wait()
                row["action_on_sandbox_copy"] = action_on_copy(copy, py, ws, key, red)
                pacer.done()
                row["comparison"] = compare(row["measured"], row["adapter_on_sandbox_copy"], row["modelled"])
            else:
                row["comparison"] = compare(row["measured"], row["adapter_on_this_response"], row["modelled"])
            result["cases"][cid] = row
        result["summary"] = {cid: {"measured_status": r["measured"]["status"],
                                   "modelled_status": r["modelled"]["status"],
                                   "adapter": (r.get("adapter_on_sandbox_copy") or r["adapter_on_this_response"]
                                               ).get("outcome"),
                                   "action": (r.get("action_on_sandbox_copy") or {}).get("licence-state"),
                                   "agrees": r["comparison"]["agrees"]} for cid, r in result["cases"].items()}
        result["disagreements"] = sorted(c for c, s in result["summary"].items() if not s["agrees"])
    finally:
        model.close()
        shutil.rmtree(parent, ignore_errors=True)
        shutil.rmtree(ws_parent, ignore_errors=True)
        for d in run_local.TEMP_DIRS:
            shutil.rmtree(d, ignore_errors=True)
        del run_local.TEMP_DIRS[:]
    text = json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    red.check(text)
    return result, text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fixture", default=DEFAULT_FIXTURE)
    ap.add_argument("--out")
    ap.add_argument("--init-fixture", action="store_true",
                    help="copy FlagParity's ~/.flagparity-t8/sandbox.json to --fixture (once; refuses placeholders)")
    ap.add_argument("--from", dest="src", default=FLAGPARITY_FIXTURE)
    a = ap.parse_args(argv)
    if a.init_fixture:
        print("fixture written: %s" % init_fixture(a.src, a.fixture))
        return 0
    if not a.out:
        ap.error("--out is required")
    if not _outside_repo(a.out) and not os.path.basename(a.out).startswith("BUSINESS-"):
        ap.error("--out inside the repository must be a BUSINESS-*.json record")
    fx = load_fixture(a.fixture)
    result, text = measure(fx)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    for cid, s in result["summary"].items():
        print("%-6s measured %s  model %s  adapter %-12s action %-14s %s" % (
            cid, s["measured_status"], s["modelled_status"], s["adapter"], s["action"] or "-",
            "agrees" if s["agrees"] else "DISAGREES"))
    print(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
