"""Build 3 tests (BUSINESS-PHASE2-3.md): T-4 (the licence modules copied from FlagParity, C6 / R-12) and T-5 (the
§2.5 states, the cache, the retries, `on-licence-loss`), the licence step in action.yml (J-1, J-2 resolved), the
invariants I-1 to I-3 with the licence step present, and the key-leak scan.

  python3.12 -m unittest discover -s action/tests -v

Nothing reaches a real host. In this process every name resolution goes through a guard that lets only loopback
through (others fail as DNS errors and are recorded). The Action runs (tests/run_local.py) use a copy of the Action
whose wrapper/licence_config.py points at the fake Polar server on 127.0.0.1 (tests/licence_harness.py); the shipped
licence_config.py (Polar production, identifiers unset) is run only where it sends nothing (RG J-37).

Optional environment:
  REPOGRANT_TEST_KEY_SENTINEL  the key prefix the tests use (default: a fresh random value per run), to grep the file
                               system for it afterwards (BUSINESS-PHASE2-3.md §3).
  REPOGRANT_TEST_MEASURED      write the measured tables (JSON, no key) to this path.
  REPOGRANT_TEST_YAML_PYTHON   a Python with PyYAML, to compare run_local's YAML reader with PyYAML (default: python3).
"""
import ast
import contextlib
import datetime as _dt
import hashlib
import io
import json
import logging
import os
import pickle
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
PROJECT = os.path.dirname(ACTION)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import licence_harness as H  # noqa: E402
import polar_fake as F  # noqa: E402
import run_local  # noqa: E402
import test_build1 as B1  # noqa: E402
import trees  # noqa: E402
from wrapper import gate, licence as L, licence_config, licence_state as LS, licence_verify as LV, polar  # noqa: E402
from wrapper import render, selection  # noqa: E402

PY = B1.PY
NAME = B1.NAME
UTC = _dt.timezone.utc
T0 = _dt.datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
D, HR = _dt.timedelta(days=1), _dt.timedelta(hours=1)
LOOPBACK = ("127.0.0.1", "localhost", "::1")
FP_ACTION = os.path.join(os.path.dirname(PROJECT), "FlagBound", "action")
FP_COMMIT = "d92a8cc99b60faeb39349f2e9b88e4bba6814157"   # BR-53: moved from 5a4903f (BR-52 synced J-78)
FP_SHA256 = {  # the copied files as they are at FP_COMMIT (sha256 of the file bytes, 2026-11-30)
    "licence.py": "73db60afe1d0c28be4a15448960a71c6e5d8f69a4ffe91c50ed8fde9a375d1e9",
    "licence_config.py": "3893f2a95805f1b85980e069193f4e7911d08b6e41df60208b28529b91008243",
    "licence_state.py": "82ebbb927804527678258be15045d0be2c5a5d7dccdbe64aecae7985ff41c3be",
    "licence_verify.py": "3f055a5c536eed9120add0389bcb7882b51e898b96459aac27b9f9d9ab4b20dc",
    "polar.py": "0907e06033a8b06800722e3b36951831ea72cff5eb56c9861575c3b341acd934",
}
# the only string constants that differ from FlagParity's code (R-19: names, prefix, product)
RENAMED = {"repogrant.licence-state/v1": "flagparity.licence-state/v1",
           "repogrant.licence-cache/v1": "flagparity.licence-cache/v1",
           "repogrant-lic-v1-": "flagparity-lic-v1-", "repogrant-licence-cache": "flagparity-licence-cache",
           "repogrant-action": "flagparity-action", "repogrant-licence-polar": "flagparity-licence-polar"}
SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"   # v7.1.0
CACHE_RESTORE = "actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"  # v6.1.0
CACHE_SAVE = "actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"        # v6.1.0
# build 2's free tier, measured with the build-2 code before any build-3 change (2026-11-28, harness, DEMO/QUIET/
# HOSTILE, name acme/demo): sha256 of the summary body, and of the finding annotations (JSON, sorted keys)
BUILD2_FREE = {
    "DEMO": ("21b2f63452fe69bc3b98e8930e9b1d7a8a259a1a1d915eff21c408a9fef6175a",
             "72047340faf972725aea7df3b829382f9df1325f00435dd4a1441ea40d135f19", 10),
    "QUIET": ("14cca25ec4deb9b92aeab61d912091b9e86b76352102ea8df84fec5d2ece2531",
              "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945", 0),
    "HOSTILE": ("e663a60710dbe465e873533ca0a9c92ec84aa34fbe59bb2409e1524e514e1471",
                "48714aefc2be66687d750722e16e57a6a2f22d291d33870777cd2db175a84ce0", 10),
}
KEY_FILES = ("licence.py", "licence_config.py", "licence_state.py", "licence_verify.py", "polar.py")
# T-11 (2026-11-30): RepoGrant's own Polar identifiers -> FlagParity's own in its licence_config.py at FP_COMMIT
# (FlagParity T-9, BZ-11; before BR-53 the pin was 5a4903f, where FlagParity had None)
RG_IDENTIFIERS = {"4fc576d3-b9c5-42de-b028-d3b2dc5a03ce": "f87072bf-f8f4-4eac-9a7d-856f46d5bebe",
                  "5ca9d4b8-ef7f-410d-8a32-cb70b8174545": "d16a1a6b-0a36-4d98-b99a-f876276f32ee"}
# RepoGrant's own top-level additions to a copied file (left out of the comparison with FlagParity's code; each must be
# there): grace_end and its `import datetime`, moved from render.py (RG J-84, BR-39)
RG_ADDED = {"licence_state.py": {"imports": {"datetime"}, "defs": {"grace_end"}}}
_START = time.time()
_RUNS = []        # every Action run report of this module, for the leak scan
MEASURED = {}
_guard = {"blocked": [], "orig": None}


def _guard_getaddrinfo(host, *a, **kw):
    h = host.decode() if isinstance(host, bytes) else host
    if h not in LOOPBACK:
        _guard["blocked"].append((h, a[0] if a else kw.get("port")))
        raise socket.gaierror(socket.EAI_NONAME, "blocked by the build-3 test guard (no real network)")
    return _guard["orig"](host, *a, **kw)


def setUpModule():
    _guard["orig"] = socket.getaddrinfo
    socket.getaddrinfo = _guard_getaddrinfo


def tearDownModule():
    socket.getaddrinfo = _guard["orig"]
    F.RELEASE[0].set()
    out = os.environ.get("REPOGRANT_TEST_MEASURED")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(MEASURED, fh, indent=1, sort_keys=True)
    H.cleanup()
    B1.tearDownModule()


def read(p, mode="r"):
    with open(p, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as fh:
        return fh.read()


def ws_of(spec):
    return B1.workspace(spec)


def act(ws, inputs=None, **kw):
    rep = run_local.run(ws, PY, inputs or {}, **kw)
    _RUNS.append(rep)
    return rep


def row(name, ws, inputs=None, **kw):
    args = H.scenario(name)
    args.update(kw)
    return act(ws, inputs, **args)


def licence_json(rep):
    return json.loads(read(os.path.join(rep["work_snapshot"], "licence.json")))


def given(outputs):
    return {k: v for k, v in outputs.items() if v}


def finding_anns(rep):
    return [a for a in rep["annotations"] if a.get("props", {}).get("title", "").startswith("RepoGrant R")]


def sha(b):
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode("utf-8")).hexdigest()


def cli_ref(ws):
    d = B1._REF.get("dir")
    if d and not os.path.isdir(d):   # an earlier module's teardown removed it
        B1._REF.clear()
    ref = B1.reference_cli_dir()
    if ref is None:
        return None
    return B1.harness.cli(PY, ref, ws, NAME)[1]


@contextlib.contextmanager
def captured():
    out, err, records = io.StringIO(), io.StringIO(), []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    root = logging.getLogger()
    handler, old = Grab(level=logging.DEBUG), root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            yield lambda: out.getvalue() + err.getvalue() + "\n".join(records)
    finally:
        root.removeHandler(handler)
        root.setLevel(old)


# ================================================================================================ T-4: the copy
class T4Copy(unittest.TestCase):
    """R-19: the five modules are FlagParity's code; only the names listed in RENAMED (and docstrings) differ."""

    @staticmethod
    def code_of(src, renames=None, added=None):
        tree = ast.parse(src)
        if added:
            keep = []
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name in added["defs"]:
                    continue
                if isinstance(node, ast.Import) and {a.name for a in node.names} <= added["imports"]:
                    continue
                keep.append(node)
            tree.body = keep
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body \
                    and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) \
                    and isinstance(node.body[0].value.value, str):
                node.body[0].value.value = "<docstring>"
            if renames and isinstance(node, ast.Constant) and isinstance(node.value, str):
                node.value = renames.get(node.value, node.value)
        return ast.dump(tree, include_attributes=False)

    def test_code_is_flagparitys_but_for_the_names(self):
        if not os.path.isdir(FP_ACTION):
            self.skipTest(B1.NEEDS_FLAGBOUND)
        for f in KEY_FILES:
            with self.subTest(f):
                src_fp = read(os.path.join(FP_ACTION, "wrapper", f), "rb")
                ours = read(os.path.join(ACTION, "wrapper", f))
                if sha(src_fp) != FP_SHA256[f]:
                    self.skipTest("FlagParity's %s changed since %s" % (f, FP_COMMIT[:7]))
                renames = dict(RENAMED, **RG_IDENTIFIERS) if f == "licence_config.py" else RENAMED
                self.assertEqual(self.code_of(ours, renames, RG_ADDED.get(f)), self.code_of(src_fp.decode("utf-8")), f)
                self.assertIn(FP_COMMIT, ours)
                self.assertIn(FP_SHA256[f], ours)
                self.assertNotIn("flagparity", ours.split('"""', 2)[2].lower())  # outside the module docstring

    def test_rg_additions_are_exactly_the_listed_ones(self):
        """RG J-84: licence_state.py's only additions are grace_end and `import datetime`; FlagParity's file has
        neither (so the comparison above leaves out nothing else)."""
        for f, added in RG_ADDED.items():
            tree = ast.parse(read(os.path.join(ACTION, "wrapper", f)))
            defs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
            imports = {a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names}
            self.assertLessEqual(added["defs"], defs, f)
            self.assertLessEqual(added["imports"], imports, f)
            if os.path.isdir(FP_ACTION):
                fp = ast.parse(read(os.path.join(FP_ACTION, "wrapper", f)))
                self.assertFalse(added["defs"] & {n.name for n in fp.body if isinstance(n, ast.FunctionDef)}, f)
                self.assertFalse(added["imports"] & {a.name for n in fp.body if isinstance(n, ast.Import)
                                                     for a in n.names}, f)
        self.assertEqual(LS.grace_end("2026-12-09T00:00:00Z"), "2026-12-23")
        self.assertEqual(LS.grace_end("2028-02-20T23:59:59Z"), "2028-03-05")   # leap year
        self.assertEqual(LS.grace_end("2026-12-25T12:00:00Z"), "2027-01-08")   # year end

    def test_names_and_numbers(self):
        self.assertEqual(LS.SCHEMA, "repogrant.licence-state/v1")
        self.assertEqual(L.CACHE_SCHEMA, "repogrant.licence-cache/v1")
        self.assertEqual(L.CACHE_PREFIX, "repogrant-lic-v1-")
        self.assertEqual(L.CACHE_DIRNAME, "repogrant-licence-cache")
        self.assertEqual(polar.USER_AGENT, "repogrant-action")
        # R-3 = FlagParity's R-3: cache 24 h, grace 14 d, notice 30 d, 3 attempts, 30 s in all
        self.assertEqual(L.FRESH, _dt.timedelta(hours=24))
        self.assertEqual((LS.GRACE_DAYS, LS.NOTICE_DAYS), (14, 30))
        self.assertEqual((LV.PER_REQUEST_TIMEOUT_S, LV.TOTAL_BUDGET_S, LV.MAX_ATTEMPTS), (10.0, 30.0, 3))
        self.assertEqual((LV.BACKOFF_S, LV.RETRY_AFTER_CAP_S, LV.RETRY_JITTER_S), ((1.0, 2.0, 4.0), 10.0, (0.0, 2.0)))
        self.assertEqual(LS.STATES, ("FREE_NO_KEY", "FREE_INVALID", "FREE_EXPIRED", "PAID_CACHED", "PAID_VERIFIED",
                                     "PAID_EXPIRY_GRACE", "PAID_UNVERIFIED"))

    def test_identifiers_set_by_t11(self):
        """J-37 / P-1, closed by T-11 (2026-11-30): organization_id / benefit_id are RepoGrant's own; the endpoint is
        Polar production only. (Before T-11 both were None; that path is test_unset_identifiers_fail_open_....)"""
        self.assertEqual((licence_config.ORGANIZATION_ID, licence_config.BENEFIT_ID), tuple(RG_IDENTIFIERS))
        self.assertEqual(licence_config.provider_ref(), dict(zip(("organization_id", "benefit_id"), RG_IDENTIFIERS)))
        self.assertEqual(licence_config.BASE_URL, "https://api.polar.sh")
        self.assertEqual(licence_config.adapter().base_url, polar.PRODUCTION)
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            self.assertNotIn("sandbox", fh.read().lower())

    def test_modules_print_nothing_and_read_no_environment(self):
        for f in KEY_FILES:
            src = read(os.path.join(ACTION, "wrapper", f))
            for bad in ("os.environ", "getenv", "print(", "logging", "sys.stdout", "sys.stderr", "traceback"):
                self.assertNotIn(bad, src, (f, bad))


# ================================================================================================ T-4: C6 adapter
class _AdapterBase(unittest.TestCase):
    KEY = F.key("c6")
    REF = {"organization_id": F.ORG, "benefit_id": F.BENEFIT}

    @classmethod
    def setUpClass(cls):
        F.RELEASE[0] = threading.Event()
        cls.fake = F.FakePolar()

    @classmethod
    def tearDownClass(cls):
        F.RELEASE[0].set()
        cls.fake.close()

    def call(self, scenario=None, key=None, ref=None, timeout_s=LV.PER_REQUEST_TIMEOUT_S, base=None):
        if scenario is not None:
            self.fake.scenario = scenario
        req = LV.Request(key if key is not None else self.KEY, self.REF if ref is None else ref, timeout_s)
        with captured() as text:
            res = LV.validate(req, polar.PolarAdapter(self.fake.base if base is None else base))
            printed = text()
        self.assertIsInstance(res, LV.Result)
        for blob in (repr(res), json.dumps(res.to_dict()), printed):
            for s in (self.KEY, F.EMAIL, F.CUSTOMER_NAME):
                self.assertNotIn(s, blob)
        return res


def G(**over):
    return F.granted(_AdapterBase.KEY, **over)


MAPPING = [  # (name, scenario, outcome, detail, expires_at, retry_after)  -- the recorded-response fixture
    ("200 documented, expires_at with microseconds Z", F.json_resp(200, G()), LV.VALID, "http_200",
     "2027-11-27T09:30:00Z", None),
    ("200 documented, expires_at null", F.json_resp(200, G(expires_at=None)), LV.VALID, "http_200", None, None),
    ("200 documented, expires_at +09:00", F.json_resp(200, G(expires_at="2027-11-27T09:00:00+09:00")), LV.VALID,
     "http_200", "2027-11-27T00:00:00Z", None),
    ("200 documented, benefit_id upper case", F.json_resp(200, G(benefit_id=F.BENEFIT.upper())), LV.VALID,
     "http_200", "2027-11-27T09:30:00Z", None),
    ("404 documented ResourceNotFound", F.json_resp(404, F.NOT_FOUND), LV.INVALID, "http_404", None, None),
    ("404 HTML page", F.raw_resp(404, b"<html>Not Found</html>", "text/html"), LV.MISCONFIGURED,
     "http_404_unrecognised", None, None),
    ("404 empty body", F.raw_resp(404, b""), LV.MISCONFIGURED, "http_404_unrecognised", None, None),
    ("404 JSON, another error", F.json_resp(404, {"error": "NotFound", "detail": "x"}), LV.MISCONFIGURED,
     "http_404_unrecognised", None, None),
    ("404 JSON, error in lower case", F.json_resp(404, {"error": "resourcenotfound"}), LV.MISCONFIGURED,
     "http_404_unrecognised", None, None),
    ("404 JSON array", F.json_resp(404, [F.NOT_FOUND]), LV.MISCONFIGURED, "http_404_unrecognised", None, None),
    ("404 JSON without error", F.json_resp(404, {"detail": "Not Found"}), LV.MISCONFIGURED,
     "http_404_unrecognised", None, None),
    ("429 Retry-After: 2", F.json_resp(429, {"detail": "Too Many Requests"}, {"Retry-After": "2"}), LV.TRANSIENT,
     "http_429", None, 2.0),
    ("429 Retry-After HTTP-date (+3 s)", F.retry_after_date, LV.TRANSIENT, "http_429", None, 3.0),
    ("429 without Retry-After", F.json_resp(429, {"detail": "x"}), LV.TRANSIENT, "http_429", None, None),
    ("500", F.raw_resp(500, b"Internal Server Error", "text/plain"), LV.TRANSIENT, "http_5xx", None, None),
    ("502 HTML", F.raw_resp(502, b"<html>Bad Gateway</html>", "text/html"), LV.TRANSIENT, "http_5xx", None, None),
    ("503 with Retry-After", F.raw_resp(503, b"", headers={"Retry-After": "5"}), LV.TRANSIENT, "http_5xx", None,
     None),
    ("408", F.raw_resp(408, b""), LV.TRANSIENT, "http_408", None, None),
    ("422 (echoes the key)", F.json_resp(422, {"detail": [{"loc": ["body", "key"], "msg": "bad",
                                                            "input": _AdapterBase.KEY}]}),
     LV.MISCONFIGURED, "http_422", None, None),
    ("400", F.json_resp(400, {"error": "BadRequest"}), LV.MISCONFIGURED, "http_400", None, None),
    ("401", F.raw_resp(401, b""), LV.MISCONFIGURED, "http_4xx_other", None, None),
    ("201", F.json_resp(201, G()), LV.MISCONFIGURED, "http_2xx_other", None, None),
    ("200 HTML (not JSON)", F.raw_resp(200, b"<html>captive portal</html>", "text/html"), LV.TRANSIENT, "bad_json",
     None, None),
    ("200 empty body", F.raw_resp(200, b""), LV.TRANSIENT, "bad_json", None, None),
    ("200 truncated JSON", F.truncated(_AdapterBase.KEY), LV.TRANSIENT, "bad_json", None, None),
    ("200 larger than 1 MiB", F.too_large(polar.MAX_BODY_BYTES), LV.TRANSIENT, "body_too_large", None, None),
    ("connection closed without a response", F.close_silently, LV.TRANSIENT, "connection", None, None),
    ("garbage status line", F.garbage_status, LV.TRANSIENT, "bad_http", None, None),
]

# C6: answers whose shape is not the documented one -> MISCONFIGURED (missing field, wrong type, status not
# granted, another benefit)
SHAPE = [
    ("missing status", F.without(G(), "status"), "bad_schema"),
    ("missing benefit_id", F.without(G(), "benefit_id"), "bad_schema"),
    ("missing expires_at", F.without(G(), "expires_at"), "bad_schema"),
    ("benefit_id not a string (number)", G(benefit_id=12345), "bad_schema"),
    ("benefit_id null", G(benefit_id=None), "bad_schema"),
    ("benefit_id a list", G(benefit_id=[F.BENEFIT]), "bad_schema"),
    ("status a number", G(status=1), "unexpected_status"),
    ("status null", G(status=None), "unexpected_status"),
    ("status a list", G(status=["granted"]), "unexpected_status"),
    ("status revoked", G(status="revoked"), "unexpected_status"),
    ("status disabled", G(status="disabled"), "unexpected_status"),
    ("status Granted (case)", G(status="Granted"), "unexpected_status"),
    ("another benefit_id", G(benefit_id=F.OTHER_BENEFIT), "benefit_mismatch"),
    ("expires_at a number", G(expires_at=1830000000), "bad_expires_at"),
    ("expires_at an object", G(expires_at={"t": "2027-01-01T00:00:00Z"}), "bad_expires_at"),
    ("expires_at without offset", G(expires_at="2027-11-27T00:00:00"), "bad_expires_at"),
    ("expires_at date only", G(expires_at="2027-11-27"), "bad_expires_at"),
    ("expires_at 2027-02-30", G(expires_at="2027-02-30T00:00:00Z"), "bad_expires_at"),
    ("body a list", [G()], "bad_schema"),
    ("body a string", "granted", "bad_schema"),
    ("body a number", 200, "bad_schema"),
    ("body null", None, "bad_schema"),
]


class RecordingDict(dict):
    """Records which keys the adapter reads; anything that would read all of them is recorded as '*'."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.read = []

    def __getitem__(self, k):
        self.read.append(k)
        return super().__getitem__(k)

    def get(self, k, default=None):
        self.read.append(k)
        return super().get(k, default)

    def __contains__(self, k):
        self.read.append(k)
        return super().__contains__(k)

    def _all(self, name):
        def f(*a, **kw):
            self.read.append("*")
            return getattr(super(RecordingDict, self), name)(*a, **kw)
        return f

    def keys(self):
        return self._all("keys")()

    def items(self):
        return self._all("items")()

    def values(self):
        return self._all("values")()

    def __iter__(self):
        self.read.append("*")
        return super().__iter__()


class C6Adapter(_AdapterBase):
    """R-12 / design §2.3 and the build-3 prompt's C6 list, against the fake server."""

    def test_no_polar_version_header_and_only_three_body_fields(self):
        os.environ["GITHUB_REPOSITORY"] = "acme-c6/secret-repo"
        try:
            res = self.call(F.json_resp(200, G()))
        finally:
            del os.environ["GITHUB_REPOSITORY"]
        self.assertEqual(res.outcome, LV.VALID)
        r = self.fake.requests[-1]
        self.assertEqual((r["method"], r["path"]), ("POST", F.PATH))
        hdrs = r["headers"]
        self.assertNotIn("polar-version", hdrs)
        self.assertFalse(any("version" in h for h in hdrs), hdrs)
        self.assertEqual(set(hdrs), {"host", "accept-encoding", "content-length", "content-type", "accept",
                                     "user-agent"})
        self.assertEqual(hdrs["user-agent"], "repogrant-action")
        self.assertNotIn("authorization", hdrs)
        self.assertEqual(json.loads(r["body"]), {"key": self.KEY, "organization_id": F.ORG, "benefit_id": F.BENEFIT})
        self.assertNotIn("secret-repo", json.dumps(hdrs) + r["body"].decode())
        src = read(polar.__file__)
        self.assertNotRegex(src.lower(), r"[\"']polar-version[\"']")

    def test_200_reads_status_benefit_id_expires_at_only(self):
        seen = []
        orig = polar._json

        def recording(body):
            ok, doc = orig(body)
            if ok and isinstance(doc, dict):
                doc = RecordingDict(doc)
                seen.append(doc)
            return ok, doc
        polar._json = recording
        try:
            bodies = [G(), G(expires_at=None), F.without(G(), "status"), G(status="revoked"),
                      G(benefit_id=F.OTHER_BENEFIT), G(expires_at="tomorrow")]
            for b in bodies:
                self.call(F.json_resp(200, b))
        finally:
            polar._json = orig
        self.assertEqual(len(seen), len(bodies))
        for doc in seen:
            self.assertTrue(set(doc.read) <= {"status", "benefit_id", "expires_at"}, doc.read)
            self.assertNotIn("*", doc.read)
        # every other field may be missing or of any type: the outcome does not change
        three = {k: G()[k] for k in ("status", "benefit_id", "expires_at")}
        self.assertEqual(self.call(F.json_resp(200, three)).to_dict(), self.call(F.json_resp(200, G())).to_dict())
        junk = {k: (None if i % 3 == 0 else [i] if i % 3 == 1 else {"x": k}) for i, k in enumerate(G())}
        junk.update(three)
        self.assertEqual(self.call(F.json_resp(200, junk)).outcome, LV.VALID)
        # design §2.3 example: the 2027-01 version drops the licence key's `user_id` and `user`
        self.assertEqual(self.call(F.json_resp(200, F.without(F.without(G(), "user_id"), "user"))).outcome,
                         LV.VALID)

    def test_404_reads_error_only(self):
        seen = []
        orig = polar._json

        def recording(body):
            ok, doc = orig(body)
            if ok and isinstance(doc, dict):
                doc = RecordingDict(doc)
                seen.append(doc)
            return ok, doc
        polar._json = recording
        try:
            self.assertEqual(self.call(F.json_resp(404, dict(F.NOT_FOUND, key=self.KEY))).outcome, LV.INVALID)
        finally:
            polar._json = orig
        self.assertEqual(seen[0].read, ["error"])

    def test_wrong_shape_is_misconfigured(self):
        rows = []
        for name, body, detail in SHAPE:
            with self.subTest(name):
                res = self.call(F.json_resp(200, body))
                self.assertEqual((res.outcome, res.detail), (LV.MISCONFIGURED, detail))
                self.assertIsNone(res.expires_at)
                rows.append({"response": "200 " + name, "outcome": res.outcome, "detail": res.detail})
        MEASURED["c6_shape"] = rows

    def test_mapping_table(self):
        rows = []
        for name, scenario, outcome, detail, exp, ra in MAPPING:
            with self.subTest(name):
                before = len(self.fake.requests)
                res = self.call(scenario)
                self.assertEqual(len(self.fake.requests), before + 1, "exactly one request, no retry")
                self.assertEqual((res.outcome, res.detail), (outcome, detail))
                self.assertEqual(res.expires_at, exp)
                if ra is None:
                    self.assertIsNone(res.retry_after_s)
                else:
                    self.assertAlmostEqual(res.retry_after_s, ra, delta=1.0)
                rows.append({"response": name, "outcome": res.outcome, "detail": res.detail})
        MEASURED["c6_mapping"] = rows
        # a 404 is INVALID only with the documented body
        invalid = [r["response"] for r in rows if r["outcome"] == LV.INVALID]
        self.assertEqual(invalid, ["404 documented ResourceNotFound"])

    def test_redirect_not_followed(self):
        other = F.FakePolar()
        try:
            other.scenario = F.json_resp(200, G())
            for code in (301, 302, 303, 307, 308):
                with self.subTest(code=code):
                    res = self.call(F.redirect_to(other.base, code))
                    self.assertEqual((res.outcome, res.detail), (LV.MISCONFIGURED, "http_3xx"))
            self.assertEqual(other.requests, [], "the key must not be sent to a redirect target")
        finally:
            other.close()

    def test_transport_failures(self):
        t0 = time.monotonic()
        res = self.call(F.hang, timeout_s=1.0)
        self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "timeout"))
        self.assertLess(time.monotonic() - t0, 1.8)
        t0 = time.monotonic()
        res = self.call(F.slow_drip, timeout_s=1.0)
        self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "timeout"))
        self.assertLess(time.monotonic() - t0, 1.8)
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.assertEqual(self.call(base="http://127.0.0.1:%d" % port).detail, "connection")
        res = self.call(F.json_resp(200, G()), base="https://127.0.0.1:%d" % self.fake.port, timeout_s=3)
        self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "tls"))

    def test_bad_configuration_sends_nothing(self):
        bad = [({"ref": {}}, "config_organization_id"),
               ({"ref": {"organization_id": None, "benefit_id": None}}, "config_organization_id"),
               ({"ref": {"organization_id": F.ORG}}, "config_benefit_id"),
               ({"ref": {"organization_id": F.ORG, "benefit_id": ""}}, "config_benefit_id"),
               ({"key": ""}, "config_key"), ({"timeout_s": 0}, "config_timeout"),
               ({"base": "https://example.com"}, "config_base_url"), ({"base": "http://api.polar.sh"}, "config_base_url")]
        self.fake.scenario = F.json_resp(200, G())
        before, blocked = len(self.fake.requests), len(_guard["blocked"])
        for kw, detail in bad:
            with self.subTest(kw=repr(kw)):
                res = self.call(**kw)
                self.assertEqual((res.outcome, res.detail), (LV.MISCONFIGURED, detail))
        self.assertEqual(len(self.fake.requests), before)
        self.assertEqual(len(_guard["blocked"]), blocked)

    def test_production_endpoint_is_never_contacted(self):
        before = len(_guard["blocked"])
        res = LV.validate(LV.Request(self.KEY, self.REF, 5), polar.PolarAdapter())
        self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "dns"))
        self.assertEqual(_guard["blocked"][before:], [("api.polar.sh", 443)])

    def test_request_and_result_never_show_the_key(self):
        req = LV.Request(self.KEY, self.REF)
        for blob in (repr(req), str(req), "{}".format(req)):
            self.assertNotIn(self.KEY, blob)
        with self.assertRaises(TypeError):
            pickle.dumps(req)

        class Boom(object):
            provider = "polar"

            def validate(self, r):
                raise RuntimeError("leaky " + r.key)
        res = LV.validate(req, Boom())
        self.assertEqual((res.outcome, res.detail), (LV.MISCONFIGURED, "internal"))
        self.assertNotIn(self.KEY, repr(res))


# ================================================================================================ T-5: unit
class FakeClock(object):
    def __init__(self, now=T0):
        self.t, self.m, self.sleeps = now, 1000.0, []

    def now(self):
        return self.t

    def monotonic(self):
        return self.m

    def sleep(self, s):
        self.sleeps.append(s)
        self.advance(s)

    def advance(self, s):
        self.m += s
        self.t += _dt.timedelta(seconds=s)


class FixedRng(object):
    def __init__(self, value):
        self.value = value

    def uniform(self, a, b):
        return min(max(self.value, a), b)


class Script(object):
    def __init__(self, clock, results, cost=0.1):
        self.clock, self.results, self.cost, self.timeouts = clock, list(results), cost, []

    def __call__(self, timeout_s):
        self.timeouts.append(timeout_s)
        r = self.results.pop(0)
        self.clock.advance(timeout_s if r.detail == "timeout" else min(self.cost, timeout_s))
        return r


def R(outcome, detail, expires_at=None, retry_after_s=None):
    return LV.Result(outcome, "polar", detail, expires_at, retry_after_s)


VALID_FAR = R(LV.VALID, "http_200", "2027-11-27T00:00:00Z")
INVALID = R(LV.INVALID, "http_404")
T5XX = R(LV.TRANSIENT, "http_5xx")
TIMEOUT = R(LV.TRANSIENT, "timeout")
MISCONF = R(LV.MISCONFIGURED, "bad_schema")
UKEY = "unit-test-key-not-a-secret"
KH = L.key_hash("polar", F.ORG, UKEY)


def rec(state, outcome, checked, last_valid, expires):
    f = lambda t: t if (t is None or isinstance(t, str)) else L.fmt(t)  # noqa: E731
    return {"schema": L.CACHE_SCHEMA, "key_hash": KH, "provider": "polar", "state": state, "outcome": outcome,
            "checked_at": f(checked), "last_valid_at": f(last_valid), "expires_at": f(expires)}


def decide(record, results, now=T0, rng=None):
    clock = FakeClock(now)
    script = Script(clock, results)
    return L.decide(UKEY, record, script, clock, rng or FixedRng(0.0), "polar", F.ORG), script, clock


class T5StateMachine(unittest.TestCase):
    """The 9 rows of §2.5 with their boundaries, on a fake clock (FlagParity's table, unchanged)."""

    def check(self, d, state, row_no, saved, n_calls, script):
        self.assertEqual((d.doc["state"], d.row), (state, row_no))
        self.assertEqual(d.record is not None, saved)
        self.assertEqual(len(script.timeouts), n_calls)
        LS.validate(d.doc)
        if d.record:
            self.assertEqual(d.record["schema"], "repogrant.licence-cache/v1")
            self.assertIsNotNone(L.validate_record(d.record, KH, "polar"))

    def test_key_and_cache_key(self):
        for raw in (UKEY, UKEY + "\n", UKEY + "\r\n", "  " + UKEY + "\t"):
            self.assertEqual(L.normalise_key(raw), UKEY)
        for raw in ("", " ", "\n", None):
            self.assertEqual(L.decide(L.normalise_key(raw), None, None, FakeClock()).doc, LS.free_no_key())
        primary, prefix = L.cache_keys(KH, T0)
        self.assertEqual(prefix, "repogrant-lic-v1-%s-" % KH[:32])
        self.assertEqual(primary, prefix + "20261128")
        self.assertNotIn(UKEY, primary)
        self.assertEqual(KH, hashlib.sha256(("polar\0%s\0%s" % (F.ORG, UKEY)).encode()).hexdigest())
        # the FlagParity prefix and RepoGrant's cannot collide in one repository's cache
        self.assertFalse(primary.startswith("flagparity-"))

    def test_rows_1_to_4(self):
        s = Script(FakeClock(), [])
        d = L.decide("", None, s, FakeClock())
        self.assertEqual((d.row, d.doc["state"], s.timeouts), (1, "FREE_NO_KEY", []))
        d, s, _ = decide(rec("PAID_VERIFIED", "VALID", T0 - 23 * HR, T0 - 23 * HR, "2027-11-27T00:00:00Z"), [])
        self.check(d, "PAID_CACHED", 2, False, 0, s)
        for lv in (T0 - 24 * HR, T0 + HR):   # 24 h is no longer fresh; the future is not fresh either
            d, s, _ = decide(rec("PAID_VERIFIED", "VALID", lv, lv, "2027-11-27T00:00:00Z"), [VALID_FAR])
            self.check(d, "PAID_VERIFIED", 4, True, 1, s)
        d, s, _ = decide(rec("FREE_INVALID", "INVALID", T0 - 23 * HR, None, None), [VALID_FAR])
        self.check(d, "FREE_INVALID", 3, False, 0, s)
        d, s, _ = decide(rec("FREE_EXPIRED", "INVALID", T0 - HR, T0 - 40 * D, T0 - 20 * D), [])
        self.check(d, "FREE_EXPIRED", 3, False, 0, s)
        d, s, _ = decide(rec("PAID_EXPIRY_GRACE", "INVALID", T0 - HR, T0 - 20 * D, T0 - 14 * D), [])
        self.check(d, "FREE_EXPIRED", 3, False, 0, s)
        for exp in ("2027-11-27T00:00:00Z", None):
            d, s, _ = decide(None, [R(LV.VALID, "http_200", exp)])
            self.check(d, "PAID_VERIFIED", 4, True, 1, s)

    def test_rows_5_to_9(self):
        for exp, state in ((T0, "PAID_EXPIRY_GRACE"), (T0 - 14 * D + _dt.timedelta(seconds=1), "PAID_EXPIRY_GRACE"),
                           (T0 - 14 * D, "FREE_EXPIRED")):
            d, s, _ = decide(None, [R(LV.VALID, "http_200", L.fmt(exp))])
            self.check(d, state, 5, True, 1, s)
        d, s, _ = decide(rec("PAID_VERIFIED", "VALID", T0 - 5 * D, T0 - 5 * D, T0 - 3 * D), [INVALID])
        self.check(d, "PAID_EXPIRY_GRACE", 5, True, 1, s)
        d, s, _ = decide(None, [INVALID])
        self.check(d, "FREE_INVALID", 6, True, 1, s)
        stale = lambda exp: rec("PAID_VERIFIED", "VALID", T0 - 30 * D, T0 - 30 * D, exp)  # noqa: E731
        for res, n, cause in ((T5XX, 3, "no_answer"), (MISCONF, 1, "action_side")):
            d, s, _ = decide(stale(T0 - 14 * D), [res] * n)
            self.check(d, "FREE_EXPIRED", 7, False, n, s)
            d, s, _ = decide(stale(T0), [res] * n)
            self.check(d, "PAID_EXPIRY_GRACE", 8, False, n, s)
            for record in (None, stale(T0 + D), stale(None)):
                d, s, _ = decide(record, [res] * n)
                self.check(d, "PAID_UNVERIFIED", 9, False, n, s)
                self.assertEqual(d.doc["unverified_cause"], cause)

    def test_foreign_or_bad_records_are_ignored(self):
        other = dict(rec("PAID_VERIFIED", "VALID", T0 - HR, T0 - HR, None), key_hash="0" * 64)
        d, s, _ = decide(other, [INVALID])
        self.check(d, "FREE_INVALID", 6, True, 1, s)
        good = rec("PAID_VERIFIED", "VALID", T0 - HR, T0 - HR, None)
        for b in (dict(good, schema="flagparity.licence-cache/v1"), dict(good, provider="dodo"), dict(good, extra=1),
                  dict(good, state="PAID_CACHED"), dict(good, last_valid_at=None), [], None):
            self.assertIsNone(L.validate_record(b, KH, "polar"), b)

    def test_notice(self):
        for delta, want in ((30 * D, 30), (30 * D + _dt.timedelta(seconds=1), None), (10 * D + 12 * HR, 10), (HR, 0)):
            d, _, _ = decide(None, [R(LV.VALID, "http_200", L.fmt(T0 + delta))])
            self.assertEqual(d.doc["expiry_notice_days"], want, delta)


class T5Retries(unittest.TestCase):
    """§2.3 / R-3: at most 3 requests, 30 s in all; 429 and 5xx are retried, then fail-open."""

    def run_script(self, results, rng=None, cost=0.1):
        clock = FakeClock()
        script = Script(clock, results, cost)
        start = clock.monotonic()
        res, attempts = L.verify_with_retries(script, clock, rng or FixedRng(0.0))
        return res, script, clock, clock.monotonic() - start

    def test_backoff_and_429(self):
        res, s, c, spent = self.run_script([TIMEOUT] * 3)
        self.assertEqual((s.timeouts, c.sleeps), ([10.0, 10.0, 7.0], [1.0, 2.0]))
        self.assertAlmostEqual(spent, 30.0)
        res, s, c, _ = self.run_script([T5XX, T5XX, VALID_FAR])
        self.assertEqual((res, c.sleeps), (VALID_FAR, [1.0, 2.0]))
        res, s, c, _ = self.run_script([R(LV.TRANSIENT, "http_429", retry_after_s=20.0), VALID_FAR], FixedRng(2.0))
        self.assertEqual(c.sleeps, [12.0])                 # min(20, 10) + 2
        res, s, c, _ = self.run_script([R(LV.TRANSIENT, "http_429", retry_after_s=100.0), VALID_FAR], FixedRng(2.0))
        self.assertEqual((c.sleeps, len(s.timeouts)), ([], 1))  # J-78 (BR-52): longer than the budget left -> stop
        for r in (VALID_FAR, INVALID, MISCONF):
            res, s, c, _ = self.run_script([r])
            self.assertEqual((len(s.timeouts), c.sleeps), (1, []))

    def test_never_more_than_three_or_thirty(self):
        rnd = random.Random(20261128)
        for _ in range(300):
            results = [rnd.choice([TIMEOUT, T5XX, R(LV.TRANSIENT, "http_429",
                                                    retry_after_s=rnd.choice([None, 0.0, 5.0, 60.0]))])
                       for _ in range(3)]
            res, s, c, spent = self.run_script(results, FixedRng(rnd.uniform(0, 2)), cost=rnd.uniform(0, 9))
            self.assertLessEqual(len(s.timeouts), 3)
            self.assertLessEqual(spent, 30.0 + 1e-9)

    def test_unset_identifiers_fail_open_and_send_nothing(self):
        """J-37: with identifiers unset (the shipped licence_config before T-11) any key gives PAID_UNVERIFIED /
        action_side and nothing is sent. Since T-11 the shipped file has them (test_identifiers_set_by_t11)."""
        before = len(_guard["blocked"])
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                doc, save = L.run(UKEY, d, "", licence_config.adapter(), {"organization_id": None, "benefit_id": None},
                                  FakeClock(), FixedRng(0))
            self.assertEqual((doc["state"], doc["unverified_cause"], save), ("PAID_UNVERIFIED", "action_side", False))
            self.assertEqual(LS.mode(doc), "paid")
            self.assertEqual(os.listdir(d), [])
        self.assertEqual(len(_guard["blocked"]), before)
        self.assertNotIn(UKEY, out.getvalue())


class ExitCodeUnit(unittest.TestCase):
    def test_on_licence_loss(self):
        for state in LS.STATES:
            for oll in ("free", "fail"):
                tier = "paid" if state in LS.PAID_STATES else "free"
                want = 1 if (tier == "free" and oll == "fail" and state in ("FREE_INVALID", "FREE_EXPIRED")) else 0
                self.assertEqual(gate.exit_code(tier, {"on_licence_loss": oll, "input_errors": [], "gate": None},
                                                [], 0, state), want, (state, oll))
        self.assertEqual(selection.parse_on_licence_loss(""), ("free", None))
        self.assertEqual(selection.parse_on_licence_loss(" FAIL "), ("fail", None))
        self.assertIsNotNone(selection.parse_on_licence_loss("yes")[1])


# ================================================================================================ action.yml
class ActionYml3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read(os.path.join(ACTION, "action.yml"))
        cls.meta = run_local.load_action(ACTION)
        cls.steps = cls.meta["runs"]["steps"]

    def test_steps_in_order(self):
        self.assertEqual([s["id"] for s in self.steps],
                         ["py", "init", "licence-prep", "cache-restore", "licence", "cache-save", "select", "detect",
                          "render", "cleanup"])

    def test_pins(self):
        uses = [s["uses"] for s in self.steps if "uses" in s]
        self.assertEqual(uses, [SETUP_PYTHON, CACHE_RESTORE, CACHE_SAVE])
        for u in uses:
            self.assertRegex(u, r"@[0-9a-f]{40}$")
        self.assertEqual(self.steps[0]["with"], {"python-version": "3.12", "update-environment": "false"})
        self.assertIn(SETUP_PYTHON + "  # v7.1.0", self.text)
        self.assertEqual(self.text.count("@55cc8345863c7cc4c66a329aec7e433d2d1c52a9  # v6.1.0"), 2)
        fp = os.path.join(FP_ACTION, "action.yml")
        if os.path.isfile(fp):  # the SHAs are FlagParity's (J-2)
            fptext = read(fp)
            for u in uses:
                self.assertIn("uses: " + u, fptext)

    def test_key_reaches_only_the_licence_steps_as_env(self):
        with_key = [s["id"] for s in self.steps if "inputs.licence-key" in json.dumps(s)]
        self.assertEqual(with_key, ["licence-prep", "licence"])
        for s in self.steps:
            if s["id"] in with_key:
                self.assertEqual(s["env"]["RG_LICENCE_KEY"], "${{ inputs.licence-key }}")
                self.assertNotIn("RG_LICENCE_KEY", s["run"])
                self.assertNotIn("${{", s["run"])
        for s in self.steps:
            self.assertNotIn("${{", s.get("run", ""), s["id"])   # inputs reach scripts through env only

    def test_tier_from_the_licence_step(self):
        for sid in ("select", "render"):
            s = [x for x in self.steps if x["id"] == sid][0]
            self.assertEqual(s["env"]["RG_TIER"], "${{ steps.licence.outputs.tier }}")
            self.assertIn('--tier "${RG_TIER:-free}"', s["run"])
        self.assertEqual(self.meta["outputs"]["licence-state"]["value"], "${{ steps.render.outputs.licence-state }}")

    def test_yaml_subset_reader_agrees_with_pyyaml(self):
        cand = os.environ.get("REPOGRANT_TEST_YAML_PYTHON") or shutil.which("python3")
        if not cand or subprocess.run([cand, "-c", "import yaml"], capture_output=True).returncode != 0:
            self.skipTest("no Python with PyYAML")
        code = ("import json,sys,yaml\n"
                "def s(x):\n"
                " if isinstance(x,dict): return {k:s(v) for k,v in x.items()}\n"
                " if isinstance(x,list): return [s(v) for v in x]\n"
                " if isinstance(x,bool): return 'true' if x else 'false'\n"
                " return str(x)\n"
                "print(json.dumps(s(yaml.safe_load(open(sys.argv[1],encoding='utf-8')))))")
        p = subprocess.run([cand, "-c", code, os.path.join(ACTION, "action.yml")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), self.meta)
        MEASURED["yaml_reader_checked_with"] = cand


# ================================================================================================ Action runs
ROWS = [  # (row, scenario, state, requests, saved, unverified_cause)
    ("1", None, "FREE_NO_KEY", 0, None, None),
    ("2", "row2", "PAID_CACHED", 0, False, None),
    ("3", "row3-invalid", "FREE_INVALID", 0, False, None),
    ("3", "row3-expired", "FREE_EXPIRED", 0, False, None),
    ("4", "row4", "PAID_VERIFIED", 1, True, None),
    ("5", "row5-valid-grace", "PAID_EXPIRY_GRACE", 1, True, None),
    ("5", "row5-valid-expired", "FREE_EXPIRED", 1, True, None),
    ("5", "row5-invalid-grace", "PAID_EXPIRY_GRACE", 1, True, None),
    ("5", "row5-invalid-expired", "FREE_EXPIRED", 1, True, None),
    ("6", "row6", "FREE_INVALID", 1, True, None),
    ("7", "row7", "FREE_EXPIRED", 3, False, "no_answer"),
    ("8", "row8", "PAID_EXPIRY_GRACE", 3, False, "no_answer"),
    ("9", "row9-transient", "PAID_UNVERIFIED", 3, False, "no_answer"),
    ("9", "row9-misconfigured", "PAID_UNVERIFIED", 1, False, "action_side"),
]


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class T5ActionRows(unittest.TestCase):
    """Every row of §2.5 as a run of action.yml, from the fake server and cache material only."""

    @classmethod
    def setUpClass(cls):
        cls.ws = ws_of(trees.DEMO)
        cls.ref = cli_ref(cls.ws)
        cls.reps, cls.asked = {}, {}
        srv = H.server()
        for _row, name, _state, _n, _saved, _cause in ROWS:
            k = H.key(name) if name else None
            before = srv.count(k) if k else 0
            t = time.monotonic()
            rep = row(name, cls.ws) if name else act(cls.ws)
            cls.reps[name] = (rep, time.monotonic() - t)
            cls.asked[name] = (srv.count(k) if k else 0) - before

    def test_rows(self):
        table = []
        for row_no, name, state, n, saved, cause in ROWS:
            rep, secs = self.reps[name]
            k = H.key(name) if name else None
            with self.subTest(row=row_no, scenario=name):
                self.assertEqual(rep["outputs"]["licence-state"], state)
                doc = licence_json(rep)
                self.assertEqual(LS.validate(doc)["state"], state)
                self.assertEqual(doc["unverified_cause"], cause)
                self.assertEqual(doc["key_hash_prefix"], H.khash(k)[:8] if k else None)
                self.assertEqual(self.asked[name], n)
                self.assertEqual(rep["exit_code"], 0)   # default gate none; on-licence-loss free
                ops = [(e["op"], e.get("saved")) for e in rep["cache_events"]]
                self.assertEqual(ops, [] if saved is None else [("restore", None)] + ([("save", True)] if saved else []))
                if saved:
                    primary = rep["step_outputs"]["licence-prep"]["cache-key"]
                    self.assertTrue(primary.startswith("repogrant-lic-v1-" + H.khash(k)[:32] + "-"))
                    stored = json.loads(read(os.path.join(rep["cache_store"], primary, "data", L.RECORD_NAME)))
                    self.assertEqual((stored["state"], stored["key_hash"], stored["schema"]),
                                     (state, H.khash(k), "repogrant.licence-cache/v1"))
                tier = rep["step_outputs"]["licence"]["tier"]
                self.assertEqual(tier, LS.mode(doc))
                if tier == "paid":
                    self.assertEqual(set(given(rep["outputs"])), {"licence-state", "report-path", "finding-count",
                                                                   "sarif-path", "junit-path", "gate"})
                    if self.ref is not None:
                        self.assertEqual(read(rep["outputs"]["report-path"], "rb"), self.ref, "I-1 " + str(name))
                else:
                    self.assertEqual(given(rep["outputs"]), {"licence-state": state})
                table.append({"row": row_no, "scenario": name or "(no key)", "state": state,
                              "requests": self.asked[name], "cache": ",".join(
                                  "%s%s" % (op, "" if sv is None else ("=saved" if sv else "=not-saved"))
                                  for op, sv in ops) or "-", "exit": rep["exit_code"], "seconds": round(secs, 1)})
        MEASURED["rows"] = table

    def test_banners(self):
        s = lambda name: self.reps[name][0]["summary"]  # noqa: E731
        self.assertIn("Reason: no licence key was given", s(None))
        self.assertIn("Licence: state `PAID_CACHED`", s("row2"))
        self.assertIn("was not found, was revoked or was disabled", s("row3-invalid"))
        self.assertIn("grace period has ended", s("row7"))
        self.assertIn("grace period.** Paid features stay on", s("row8"))
        self.assertIn("could not be re-checked on this run", s("row8"))
        self.assertIn("did not answer in time", s("row9-transient"))
        self.assertIn("problem on the Action's side (not your key)", s("row9-misconfigured"))
        anns = [a["message"] for a in self.reps["row9-misconfigured"][0]["annotations"]]
        self.assertTrue(any("fail-open" in m for m in anns))

    def test_i1_i3_across_states(self):
        """The verdict bytes and the summary body do not depend on the licence state (I-1, I-3)."""
        bodies = {B1.body_of(rep["summary"]) for rep, _ in self.reps.values()}
        self.assertEqual(len(bodies), 1)
        self.assertEqual(sha(bodies.pop()), BUILD2_FREE["DEMO"][0])
        for _r, name, state, _n, _s, _c in ROWS:
            if state in LS.FREE_STATES and name:
                rep = row(name, self.ws, stop_after="detect")
                if self.ref is not None:
                    self.assertEqual(read(os.path.join(rep["work"], "report.json"), "rb"), self.ref, name)
                shutil.rmtree(rep["work"], ignore_errors=True)

    def test_i2_no_licence_data_in_the_outputs(self):
        rep, _ = self.reps["row4"]
        for k in ("report-path", "sarif-path", "junit-path"):
            data = read(rep["outputs"][k], "rb")
            for s in (b"licen", b"PAID_", b"FREE_", H.khash(H.key("row4"))[:8].encode(), H.F.SENTINEL.encode()):
                self.assertNotIn(s, data, (k, s))

    def test_work_and_cache_dir_removed(self):
        rep, _ = self.reps["row4"]
        self.assertFalse(os.path.exists(rep["work"]))
        self.assertFalse(os.path.exists(rep["step_outputs"]["licence-prep"]["cache-path"]))
        self.assertEqual(sorted(os.listdir(rep["runner_temp"])), ["repogrant-out"])
        rep, _ = self.reps["row6"]   # free: nothing at all is left in RUNNER_TEMP
        self.assertEqual(os.listdir(rep["runner_temp"]), [])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class T5ActionMore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = ws_of(trees.DEMO)

    def test_on_licence_loss_fail(self):
        """Build 2's unimplemented row of the exit-code table: free + `on-licence-loss: fail` + licence lost -> 1."""
        got = {}
        for name, oll, want in (("row3-invalid", "fail", 1), ("row6", "fail", 1), ("row3-expired", "fail", 1),
                                ("row7", "fail", 1), ("row3-invalid", "free", 0), ("row3-invalid", "", 0),
                                ("row4", "fail", 0), ("row8", "fail", 0), ("row9-transient", "fail", 0)):
            rep = row(name, self.ws, {"on-licence-loss": oll})
            got[(name, oll)] = rep["exit_code"]
            self.assertEqual(rep["exit_code"], want, (name, oll))
            render_step = [s for s in rep["steps"] if s["id"] == "render"][0]
            self.assertEqual(render_step["exit_code"], want)
            self.assertTrue(all(s.get("exit_code", 0) == 0 for s in rep["steps"] if s["id"] != "render"))
            if want == 1:
                self.assertIn("**The step fails (exit 1): `on-licence-loss: fail`", rep["summary"])
                self.assertTrue(any(a["level"] == "error" and "on-licence-loss" in a["message"]
                                    for a in rep["annotations"]))
                self.assertEqual(given(rep["outputs"]), {"licence-state": rep["outputs"]["licence-state"]})
        rep = act(self.ws, {"on-licence-loss": "fail"})   # no key is not a loss
        self.assertEqual((rep["outputs"]["licence-state"], rep["exit_code"]), ("FREE_NO_KEY", 0))
        MEASURED["on_licence_loss"] = {"%s/%s" % k: v for k, v in got.items()}

    def test_on_licence_loss_bad_value(self):
        rep = row("row6", self.ws, {"on-licence-loss": "maybe"})
        self.assertEqual(rep["exit_code"], 0)
        self.assertTrue(any("`on-licence-loss` 'maybe' is not one of free, fail; `free` was used" in a["message"]
                            for a in rep["annotations"]))
        rep = row("paid-bad-oll", self.ws, {"on-licence-loss": "maybe"})
        self.assertEqual((rep["outputs"]["licence-state"], rep["exit_code"], rep["outputs"]["gate"]),
                         ("PAID_VERIFIED", 2, "error"))

    def test_one_verification_per_run_whatever_the_mode(self):
        srv = H.server()
        for mode in ("scan", "diff", "org", "bogus"):
            args = H.scenario("paid-mode-" + mode)
            n0 = srv.count(args["licence_key"])
            rep = act(self.ws, {"mode": mode, "repos": "a\nb\nc", "base-path": "x", "head-path": "y"}, **args)
            self.assertEqual(srv.count(args["licence_key"]) - n0, 1, mode)
            self.assertEqual(rep["outputs"]["licence-state"], "PAID_VERIFIED")

    def test_cache_round_trip(self):
        srv = H.server()
        for name, first, second in (("row4", "PAID_VERIFIED", "PAID_CACHED"), ("row6", "FREE_INVALID", "FREE_INVALID"),
                                    ("row5-invalid-grace", "PAID_EXPIRY_GRACE", "PAID_EXPIRY_GRACE")):
            args = H.scenario(name)
            a = act(self.ws, **args)
            n1 = srv.count(args["licence_key"])
            b = act(self.ws, **args)
            self.assertEqual((a["outputs"]["licence-state"], b["outputs"]["licence-state"]), (first, second), name)
            self.assertEqual(srv.count(args["licence_key"]), n1, name)
            self.assertEqual(b["cache_events"], [{"op": "restore", "key": a["cache_events"][0]["key"],
                                                  "matched": a["cache_events"][0]["key"], "hit": "true"}])

    def test_whitespace_in_the_secret(self):
        srv = H.server()
        base = H.scenario("paid-ws")
        k = base["licence_key"]
        for raw in (k + "\n", k + "\r\n", "  %s\t\n" % k):
            n0 = srv.count(k)
            rep = act(self.ws, **dict(base, licence_key=raw, cache_store=H.new_store()))
            self.assertEqual(rep["outputs"]["licence-state"], "PAID_VERIFIED")
            self.assertEqual(srv.count(k), n0 + 1)
            self.assertEqual(rep["step_outputs"]["licence-prep"]["cache-key"][:50],
                             "repogrant-lic-v1-%s-" % H.khash(k)[:32])

    def test_corrupt_or_foreign_cache_material_is_ignored(self):
        for raw in (b"not json", b"{}", json.dumps({"schema": L.CACHE_SCHEMA}).encode()):
            args = H.scenario("row6")
            H.seed(args["cache_store"], args["licence_key"], None, raw=raw)
            self.assertEqual(act(self.ws, **args)["outputs"]["licence-state"], "FREE_INVALID", raw)
        args = H.scenario("row6")
        forged = H.record(H.key("someone-else"), "PAID_VERIFIED", "VALID", H.now(), H.now(), None)
        H.seed(args["cache_store"], args["licence_key"], forged)
        self.assertEqual(act(self.ws, **args)["outputs"]["licence-state"], "FREE_INVALID")
        # a FlagParity record under the RepoGrant key is not RepoGrant's
        args = H.scenario("row6")
        fp = dict(H.record(args["licence_key"], "PAID_VERIFIED", "VALID", H.now(), H.now(), None),
                  schema="flagparity.licence-cache/v1")
        H.seed(args["cache_store"], args["licence_key"], fp)
        self.assertEqual(act(self.ws, **args)["outputs"]["licence-state"], "FREE_INVALID")

    def test_fork_pull_request_reason(self):
        fork = {"repository": "acme/demo", "event_name": "pull_request",
                "event": {"pull_request": {"head": {"repo": {"full_name": "someone/demo-fork"}}}}}
        rep = act(self.ws, github=fork)
        self.assertEqual((rep["outputs"]["licence-state"], rep["exit_code"]), ("FREE_NO_KEY", 0))
        self.assertIn("pull request from a fork (`someone/demo-fork`), and GitHub does not pass secrets", rep["summary"])
        same = {"repository": "acme/demo", "event_name": "pull_request",
                "event": {"pull_request": {"head": {"repo": {"full_name": "acme/demo"}}}}}
        rep = act(self.ws, github=same)
        self.assertIn("Reason: no licence key was given", rep["summary"])
        self.assertNotIn("fork", rep["summary"])
        self.assertEqual(B1.body_of(rep["summary"]), B1.body_of(act(self.ws, github=fork)["summary"]))

    def test_shipped_build_with_an_unknown_key_stays_free(self):
        """J-37 closed by T-11, measured: the shipped identifiers (a copy that differs in BASE_URL only, pointed at
        the fake), with a key Polar does not know, give FREE_INVALID and no paid file. Before T-11 the shipped action/
        ran paid (PAID_UNVERIFIED, action_side) with any key. The shipped action/ itself is no longer run with a key:
        it would ask the real Polar (run_local refuses it)."""
        with self.assertRaises(ValueError):
            act(self.ws, licence_key=H.key("shipped-build"))
        fake = F.FakePolar()
        try:
            fake.registry = {}
            parent = tempfile.mkdtemp(prefix="rg-action-base-url-")
            H.TEMP_DIRS.append(parent)
            copy = H.make_base_url_copy(parent, fake.base)
            rep = act(self.ws, licence_key=H.key("shipped-build"), action_dir=copy, cache_store=H.new_store())
            self.assertEqual(rep["outputs"]["licence-state"], "FREE_INVALID")
            self.assertFalse(rep["outputs"].get("sarif-path"))
            self.assertEqual([r["sent"] for r in fake.requests], [licence_config.provider_ref()])
        finally:
            fake.close()

    def test_tier_must_match_licence_json(self):
        """J-38: the entry called with --tier paid after a FREE_* licence step runs free and records an error."""
        rep = act(self.ws, stop_after="licence")
        work = rep["work"]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RG_", "GITHUB_", "RUNNER_"))}
        env.update(GITHUB_WORKSPACE=self.ws, RUNNER_TEMP=rep["runner_temp"], RG_NAME=NAME)
        for step in ("select", "detect", "render"):
            p = subprocess.run([PY, "-E", "-s", "-X", "utf8", "-m", "wrapper", step, "--work", work] +
                               (["--tier", "paid"] if step != "detect" else []), cwd=ACTION, env=env,
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Free tier", p.stdout + "")  # summary goes to stdout without GITHUB_STEP_SUMMARY
        self.assertIn("is not the licence state's (FREE_NO_KEY); the run is free", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(rep["runner_temp"], "repogrant-out")))
        shutil.rmtree(work, ignore_errors=True)

    def test_licence_step_bug_fails_open_without_the_message(self):
        """A bug of ours in the licence step: with a key, PAID_UNVERIFIED / action_side; the error is recorded with
        the exception type only."""
        copy = H.make_copy(tempfile.mkdtemp(prefix="rg-action-bug-"))
        H.TEMP_DIRS.append(os.path.dirname(copy))
        p = os.path.join(copy, "wrapper", "licence.py")
        src = read(p).replace("def run(raw_key, cache_dir, cache_hit, adapter, provider_ref, clock=None, rng=None):\n",
                              "def run(raw_key, cache_dir, cache_hit, adapter, provider_ref, clock=None, rng=None):\n"
                              "    raise RuntimeError('boom ' + raw_key)\n")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(src)
        k = H.key("bug")
        rep = act(self.ws, licence_key=k, action_dir=copy)
        self.assertEqual(rep["outputs"]["licence-state"], "PAID_UNVERIFIED")
        self.assertIn("internal error (licence): RuntimeError", rep["summary"])
        self.assertNotIn("boom", json.dumps(rep))

    def test_invariant_free_behaviour_is_build2s(self):
        """I-3 / the build-3 prompt: with no key (and with a lost key) the free tier is what build 2 did: no file,
        exit 0, the same summary body and the same finding annotations; the only output is `licence-state`."""
        measured = {}
        for spec_name in ("DEMO", "QUIET", "HOSTILE"):
            ws = ws_of(getattr(trees, spec_name))
            body_sha, ann_sha, n = BUILD2_FREE[spec_name]
            for label, rep in (("no key", act(ws, {"fail-on": "any", "out-dir": "out"})),
                               ("lost key", row("row6", ws, {"fail-on": "any", "out-dir": "out"}))):
                with self.subTest(tree=spec_name, case=label):
                    self.assertEqual(rep["exit_code"], 0)
                    self.assertTrue(all(s.get("exit_code", 0) == 0 for s in rep["steps"]))
                    self.assertEqual(sha(B1.body_of(rep["summary"])), body_sha)
                    fa = finding_anns(rep)
                    self.assertEqual(len(fa), n)
                    self.assertEqual(sha(json.dumps(fa, sort_keys=True)), ann_sha)
                    self.assertEqual(set(given(rep["outputs"])), {"licence-state"})
                    self.assertEqual(os.listdir(rep["runner_temp"]), [])
                    self.assertFalse(os.path.exists(os.path.join(ws, "out")))
                    self.assertFalse(os.path.exists(rep["work"]))
                    measured["%s/%s" % (spec_name, label)] = rep["outputs"]["licence-state"]
            self.assertEqual(trees.imported_markers(ws), [])
        MEASURED["free_unchanged"] = measured

    def test_key_presence_does_not_change_the_verdict(self):
        ref = cli_ref(self.ws)
        if ref is None:
            self.skipTest(B1.NEEDS_EXPORT)
        reps = [act(self.ws, stop_after="detect"), row("row4", self.ws, stop_after="detect"),
                row("row6", self.ws, stop_after="detect"),
                row("row9-transient", self.ws, stop_after="detect", extra_env={"TZ": "Pacific/Kiritimati"})]
        for rep in reps:
            self.assertEqual(read(os.path.join(rep["work"], "report.json"), "rb"), ref)
            shutil.rmtree(rep["work"], ignore_errors=True)


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class T5Parallel429(unittest.TestCase):
    """§2.3: N jobs on a cold cache at once against a 3 req/s limit (429 + Retry-After: 1 above it): none fails or
    falls to free, each makes at most 3 requests, the first save wins and the others only warn."""
    N = 6

    def test_parallel(self):
        srv = H.server()
        k = H.key("parallel")
        srv.behaviours[k] = ("rate", 3, F.FAR_EXPIRY)
        store, ws = H.new_store(), ws_of(trees.QUIET)
        reps, errs = [None] * self.N, []

        def one(i):
            try:
                t = time.monotonic()
                reps[i] = (run_local.run(ws, PY, {}, licence_key=k, action_dir=H.action_copy(), cache_store=store),
                           time.monotonic() - t)
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        threads = [threading.Thread(target=one, args=(i,)) for i in range(self.N)]
        t0 = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        wall = time.monotonic() - t0
        self.assertEqual(errs, [])
        _RUNS.extend(r for r, _ in reps)
        states = [r["outputs"]["licence-state"] for r, _ in reps]
        self.assertTrue(set(states) <= {"PAID_VERIFIED", "PAID_UNVERIFIED", "PAID_CACHED"}, states)
        self.assertTrue(all(r["exit_code"] == 0 for r, _ in reps))
        statuses = srv.statuses(k)
        self.assertLessEqual(len(statuses), 3 * self.N)
        saves = [e for r, _ in reps for e in r["cache_events"] if e["op"] == "save"]
        self.assertLessEqual(sum(1 for e in saves if e["saved"]), 1)
        MEASURED["parallel_429"] = {"jobs": self.N, "states": {s: states.count(s) for s in sorted(set(states))},
                                    "requests": len(statuses), "http_429": statuses.count(429),
                                    "http_200": statuses.count(200), "saves_won": sum(1 for e in saves if e["saved"]),
                                    "save_warnings": sum(1 for e in saves if not e["saved"]),
                                    "max_run_s": round(max(s for _, s in reps), 1), "wall_s": round(wall, 1)}


# ================================================================================================ the rest
class OnlyTheLicenceStageUsesNetworkAndClock(unittest.TestCase):
    """Design §1.1 / the build-3 prompt: network and clock only in the licence stage; the detector and render are
    build 2's (the detector and vendor/ are unchanged: test_build1 checks vendor/ against MANIFEST.json)."""
    NETWORK = re.compile(r"^\s*(import|from)\s+(socket|http|ssl|urllib\.request|threading|asyncio)\b|urlopen", re.M)
    CLOCK = re.compile(r"\btime\.(time|monotonic|sleep|perf_counter)\b|\.now\(|utcnow|\brandom\b|\bimport time\b")

    def test_static(self):
        wrapper = os.path.join(ACTION, "wrapper")
        for f in sorted(os.listdir(wrapper)):
            if not f.endswith(".py") or f in KEY_FILES:
                continue
            src = read(os.path.join(wrapper, f))
            self.assertIsNone(self.NETWORK.search(src), f)
            self.assertIsNone(self.CLOCK.search(src), f)
        # the clock and the network are used in the licence modules (and nowhere else)
        self.assertRegex(read(os.path.join(wrapper, "licence.py")), r"time\.monotonic\(\)")
        self.assertRegex(read(os.path.join(wrapper, "polar.py")), r"import socket")

    def test_detect_and_render_steps_get_no_key(self):
        meta = run_local.load_action(ACTION)
        for s in meta["runs"]["steps"]:
            if s["id"] in ("select", "detect", "render", "cleanup", "init"):
                self.assertNotIn("RG_LICENCE_KEY", s.get("env", {}), s["id"])


class TestCopyOnly(unittest.TestCase):
    def test_test_copy_differs_in_licence_config_only(self):
        self.assertEqual(H.copy_differences(H.action_copy()), [os.path.join("wrapper", "licence_config.py")])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class ZZNoLeak(unittest.TestCase):
    """The key (sentinel) and the customer data of the fake 200 body are nowhere in what the runs generated:
    summaries, annotations, stdout, stderr, step and Action outputs, licence.json and the rest of the work
    directory, the cache directory, the cache store (what actions/cache would upload), RUNNER_TEMP (out-dir
    included), the Action copies; then every file under the temporary directory changed during this module's run."""

    def test_zz_no_key_anywhere(self):
        self.assertGreater(len(_RUNS), 30)
        needles = [F.SENTINEL.encode(), F.EMAIL.encode(), F.CUSTOMER_NAME.encode()]
        hits, scanned, roots = [], [0], set()

        def check(where, data):
            scanned[0] += 1
            for n in needles:
                if n in data:
                    hits.append((where, n[:12]))

        for rep in _RUNS:
            visible = {k: rep.get(k) for k in ("summary", "annotations", "stdout", "steps", "outputs", "step_outputs",
                                               "cache_events", "notes")}
            check("report", json.dumps(visible, ensure_ascii=False).encode("utf-8"))
            for k in ("work_snapshot", "cache_dir_snapshot", "cache_store", "runner_temp", "action_dir"):
                if rep.get(k):
                    roots.add(rep[k])
        roots.add(ACTION)
        for root in roots:
            for d, dirs, files in os.walk(root):
                if os.path.realpath(root) == os.path.realpath(ACTION):
                    dirs[:] = [x for x in dirs if x != "tests"]  # the test sources hold the fake customer data
                for f in files:
                    p = os.path.join(d, f)
                    if os.path.isfile(p) and not os.path.islink(p):
                        check(p, read(p, "rb"))
        for d, _, files in os.walk(tempfile.gettempdir()):
            for f in files:
                p = os.path.join(d, f)
                try:
                    if os.path.islink(p) or not os.path.isfile(p) or os.path.getmtime(p) < _START - 1 \
                            or os.path.getsize(p) > 64 << 20:
                        continue
                    check(p, read(p, "rb"))
                except OSError:
                    continue
        self.assertEqual(hits, [])
        self.assertGreater(scanned[0], 100)
        for rep in _RUNS:   # what licence.json and the saved cache records hold: no field beyond these (§2.7)
            lj = os.path.join(rep["work_snapshot"] or "", "licence.json")
            if os.path.isfile(lj):
                self.assertEqual(set(json.loads(read(lj))), set(LS.FIELDS))
            for e in rep["cache_events"]:
                if e["op"] == "save" and e["saved"]:
                    d = os.path.join(rep["cache_store"], e["key"], "data")
                    self.assertEqual(os.listdir(d), [L.RECORD_NAME])
                    self.assertEqual(set(json.loads(read(os.path.join(d, L.RECORD_NAME)))), set(L._RECORD_FIELDS))
        MEASURED["leak_scan"] = {"runs": len(_RUNS), "files_and_blobs_scanned": scanned[0], "hits": len(hits),
                                 "sentinel_env": bool(os.environ.get("REPOGRANT_TEST_KEY_SENTINEL"))}


if __name__ == "__main__":
    unittest.main()
