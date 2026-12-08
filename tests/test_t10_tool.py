"""tests/t10_sandbox_measure.py (the T-10 sandbox measurement tool, BR-55) run against the fake server.

The tool itself only ever talks to https://sandbox-api.polar.sh; here `measure` is given a fake server on 127.0.0.1
in place of the sandbox (the tool accepts only the sandbox or loopback, and refuses production). No request leaves the
machine: name resolution of anything but loopback is blocked in this process, and every Action run uses a copy of the
Action whose licence_config.py points at the fake.

What is checked:
  * with a fake that answers as the model (polar_fake `registry` mode), cases a-d give 200 / 404 / 404 / 404, the
    adapter VALID / INVALID / INVALID / INVALID and the Action PAID_VERIFIED / FREE_INVALID x3, every case agrees;
  * a fake that answers case b with 200 (a key found outside its organisation) is reported as a disagreement, with
    what the adapter and the Action did; the tool does not change any classification;
  * the copy differs from action/ in wrapper/licence_config.py only; the output holds no key value;
  * the fixture: placeholders are refused, a file inside the repository or readable by others is refused,
    --init-fixture copies once (0700 directory, 0600 file, the eight fields only) and never overwrites;
  * production and non-loopback endpoints are refused.
"""
import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import licence_harness as H  # noqa: E402
import polar_fake as F  # noqa: E402
import t10_sandbox_measure as T  # noqa: E402
from wrapper import polar  # noqa: E402

PY = shutil.which("python3.12")
LOOPBACK = ("127.0.0.1", "localhost", "::1")
_guard = {"orig": None, "blocked": []}
TEMPS = []


def _guard_getaddrinfo(host, *a, **kw):
    h = host.decode() if isinstance(host, bytes) else host
    if h not in LOOPBACK:
        _guard["blocked"].append(h)
        raise socket.gaierror(socket.EAI_NONAME, "blocked by the T-10 tool test guard (no real network)")
    return _guard["orig"](host, *a, **kw)


def setUpModule():
    _guard["orig"] = socket.getaddrinfo
    socket.getaddrinfo = _guard_getaddrinfo


def tearDownModule():
    socket.getaddrinfo = _guard["orig"]
    for d in TEMPS:
        shutil.rmtree(d, ignore_errors=True)


def tmp():
    d = tempfile.mkdtemp(prefix="rg-t10-test-")
    TEMPS.append(d)
    return d


def fixture():
    fx = {k: str(uuid.uuid4()) for k in T.IDS}
    fx.update(key_a1=F.key("t10-a1"), key_a2=F.key("t10-a2"), key_b=F.key("t10-b"))
    return fx


def placeholders(form="PASTE: the %s here"):
    """The form of the template in ~/.flagparity-t8/sandbox.json ("PASTE: ..." with spaces), or another one."""
    return {k: form % k for k in T.FIELDS}


def sandbox_like(fx, b_found_in_a=False):
    """A fake standing in for the sandbox, answering as the model (or, with b_found_in_a, finding key_b in org_a)."""
    fake = F.FakePolar()
    fake.registry = {fx["key_a1"]: (fx["org_a"], fx["benefit_a1"]), fx["key_a2"]: (fx["org_a"], fx["benefit_a2"]),
                     fx["key_b"]: ((fx["org_a"], fx["benefit_a1"]) if b_found_in_a else (fx["org_b"], fx["benefit_b"]))}
    for k in T.KEYS:
        fake.behaviours[fx[k]] = ("200", F.FAR_EXPIRY)
    return fake


@unittest.skipIf(PY is None, "python3.12 not found")
class Measure(unittest.TestCase):

    def run_tool(self, b_found_in_a=False):
        fx = fixture()
        fake = sandbox_like(fx, b_found_in_a)
        try:
            result, text = T.measure(fx, base_url=fake.base, py=PY, gap=0.0)
            sent = [(r.get("key"), r.get("sent")) for r in fake.requests]
        finally:
            fake.close()
        return fx, result, text, sent

    def test_model_agreeing_server(self):
        fx, result, text, sent = self.run_tool()
        s = result["summary"]
        self.assertEqual({c: s[c]["measured_status"] for c in "abcd"}, {"a": 200, "b": 404, "c": 404, "d": 404})
        self.assertEqual({c: s[c]["adapter"] for c in "abcd"},
                         {"a": "VALID", "b": "INVALID", "c": "INVALID", "d": "INVALID"})
        self.assertEqual({c: s[c]["action"] for c in "abcd"},
                         {"a": "PAID_VERIFIED", "b": "FREE_INVALID", "c": "FREE_INVALID", "d": "FREE_INVALID"})
        self.assertEqual((s["b-own"]["measured_status"], s["c-own"]["measured_status"]), (200, 200))
        self.assertEqual(result["disagreements"], [])
        self.assertTrue(all(v["agrees"] for v in s.values()))
        self.assertEqual(result["copy_differs_in"], [H.CONFIG_NAME])
        self.assertEqual(result["model"], {"a": 200, "b": 404, "c": 404, "d": 404})
        # a-d each: raw, adapter probe, Action run, all with org_a / benefit_a1
        A = {"organization_id": fx["org_a"], "benefit_id": fx["benefit_a1"]}
        self.assertEqual([x for k, x in sent if k == fx["key_a1"]], [A, A, A])
        self.assertEqual(sum(1 for k, x in sent if k == fx["key_b"] and x == A), 3)
        a = result["cases"]["a"]
        self.assertTrue(a["action_on_sandbox_copy"]["paid_outputs"]["sarif-path"])
        self.assertFalse(any(result["cases"]["b"]["action_on_sandbox_copy"]["paid_outputs"].values()))
        self.assertEqual(result["cases"]["d"]["measured"]["body"]["error"], "ResourceNotFound")
        self.assertTrue(a["measured"]["values"]["benefit_id_is_requested"])
        for k in T.KEYS:
            self.assertNotIn(fx[k], text)
        self.assertNotIn(F.SENTINEL, text)
        self.assertNotIn(F.EMAIL, text)
        self.assertEqual(json.loads(text)["summary"], s)

    def test_disagreement_is_reported_not_acted_on(self):
        fx, result, text, sent = self.run_tool(b_found_in_a=True)
        b = result["summary"]["b"]
        self.assertEqual((b["measured_status"], b["modelled_status"]), (200, 404))
        self.assertEqual((b["adapter"], b["action"]), ("VALID", "PAID_VERIFIED"))
        self.assertFalse(b["agrees"])
        self.assertEqual(result["disagreements"], ["b", "b-own"])
        self.assertNotIn(fx["key_b"], text)


class Guards(unittest.TestCase):

    def test_production_and_other_hosts_refused(self):
        fx = fixture()
        for url in (polar.PRODUCTION, polar.PRODUCTION + "/", "https://example.com", "http://10.0.0.1:8000"):
            with self.subTest(url):
                with self.assertRaises(SystemExit):
                    T.measure(fx, base_url=url, py=PY or sys.executable, gap=0.0)

    def test_placeholders_refused(self):
        for form in ("PASTE: the %s here", "PASTE_%s", "<%s>", "[%s]"):
            with self.subTest(form):
                self.assertEqual(len(T.check_fixture(placeholders(form))), 8)
        keys_only = dict(fixture(), key_a1="PASTE_KEY_A1")
        self.assertEqual(T.check_fixture(keys_only), ["key_a1: missing or not a key"])
        self.assertEqual(T.check_fixture(fixture()), [])
        dup = dict(fixture())
        dup["key_b"] = dup["key_a1"]
        self.assertIn("keys: not distinct", T.check_fixture(dup))
        with self.assertRaises(T.FixtureError):
            T.measure(placeholders(), base_url="http://127.0.0.1:9", py=sys.executable, gap=0.0)

    def write(self, path, doc, mode=0o600):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        os.chmod(path, mode)
        return path

    def test_load_fixture(self):
        d = tmp()
        good = self.write(os.path.join(d, "ok.json"), fixture())
        self.assertEqual(T.check_fixture(T.load_fixture(good)), [])
        with self.assertRaises(T.FixtureError):
            T.load_fixture(self.write(os.path.join(d, "open.json"), fixture(), 0o644))
        with self.assertRaises(T.FixtureError):
            T.load_fixture(self.write(os.path.join(d, "tpl.json"), placeholders()))
        with self.assertRaises(T.FixtureError):
            T.load_fixture(os.path.join(d, "missing.json"))
        with self.assertRaises(T.FixtureError):
            T.load_fixture(os.path.join(T.REPO, "sandbox.json"))  # inside the repository: refused before reading

    def test_init_fixture(self):
        d = tmp()
        src = self.write(os.path.join(d, "fp.json"), dict(fixture(), extra="not copied"))
        dst = os.path.join(d, "rg", "sandbox.json")
        self.assertEqual(T.init_fixture(src, dst), dst)
        self.assertEqual(stat.S_IMODE(os.stat(dst).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(dst)).st_mode), 0o700)
        with open(dst, encoding="utf-8") as fh:
            got = json.load(fh)
        with open(src, encoding="utf-8") as fh:
            want = {k: v for k, v in json.load(fh).items() if k in T.FIELDS}
        self.assertEqual(got, want)
        before = os.stat(dst).st_mtime_ns
        with self.assertRaises(T.FixtureError):
            T.init_fixture(src, dst)  # never overwrites
        self.assertEqual(os.stat(dst).st_mtime_ns, before)
        tpl = self.write(os.path.join(d, "tpl.json"), placeholders())
        with self.assertRaises(T.FixtureError):
            T.init_fixture(tpl, os.path.join(d, "rg2", "sandbox.json"))
        self.assertFalse(os.path.exists(os.path.join(d, "rg2", "sandbox.json")))
        with self.assertRaises(T.FixtureError):
            T.init_fixture(src, os.path.join(T.REPO, "sandbox.json"))

    def test_pacer(self):
        p = T.Pacer(0.2)
        p.wait()
        p.done()
        t0 = time.monotonic()
        p.wait()
        self.assertGreaterEqual(time.monotonic() - t0, 0.15)

    def test_not_collected_as_a_test(self):
        self.assertFalse(os.path.basename(T.__file__).startswith("test"))
        self.assertEqual(T.GAP_S >= 0.5, True)  # at most 2 requests a second against the real sandbox


if __name__ == "__main__":
    unittest.main()
