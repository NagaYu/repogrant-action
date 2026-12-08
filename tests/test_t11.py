"""T-11 (2026-11-30): RepoGrant's own Polar identifiers in wrapper/licence_config.py (P-1 / RG J-37).

What this file checks, with the SHIPPED identifiers (not the test identifiers of tests/licence_harness.py):

  * the validation request carries both identifiers (organization_id and benefit_id) and nothing else but the key;
  * a key whose organisation or benefit does not match does not open the paid features (before T-11, with the
    identifiers unset, any non-empty key opened them: the defect P-1 exists to close);
  * a matching key opens them;
  * the fail-open courtesy is unchanged (no answer, an answer that cannot be read);
  * the detector is unchanged (vendor/ byte-identical to MANIFEST.json and to the pre-T-11 tree).

Polar is a fake server on 127.0.0.1 (tests/polar_fake.py, `registry` mode: Polar's documented lookup, Gate 0 §1.2
VK — a key is found only within the organisation sent and only for the benefit sent, otherwise the documented 404).
No request leaves the machine: name resolution of anything but loopback is blocked in this process, and the Action
runs use a copy of the Action whose licence_config.py differs from the shipped one in its BASE_URL line only.
"""
import datetime as _dt
import hashlib
import json
import os
import socket
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import licence_harness as H  # noqa: E402
import polar_fake as F  # noqa: E402
import run_local  # noqa: E402
import test_build1 as B1  # noqa: E402
import trees  # noqa: E402
from wrapper import licence as L, licence_config, licence_state as LS, licence_verify as LV, polar  # noqa: E402

PY = B1.PY
UTC = _dt.timezone.utc
T0 = _dt.datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
# The owner's values (Polar product created 2026-11-30). Public identifiers, not secrets.
ORG = "4fc576d3-b9c5-42de-b028-d3b2dc5a03ce"
BENEFIT = "5ca9d4b8-ef7f-410d-8a32-cb70b8174545"
OTHER_ORG = "9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d"       # e.g. FlagParity's organisation (O-1)
OTHER_BENEFIT = F.OTHER_BENEFIT
# sha256 over "<path>\0<sha256 of the file>\n" for every file of vendor/ (19 files incl. MANIFEST.json, sorted,
# __pycache__ left out), measured on the pre-T-11 tree (2026-11-30, before licence_config.py was changed)
VENDOR_TREE_SHA256 = "3e4e8587fb74d356deffd625d777539590574be94449a8b98d513a08bf66d19d"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
_guard = {"orig": None, "blocked": []}


def _guard_getaddrinfo(host, *a, **kw):
    h = host.decode() if isinstance(host, bytes) else host
    if h not in LOOPBACK:
        _guard["blocked"].append(h)
        raise socket.gaierror(socket.EAI_NONAME, "blocked by the T-11 test guard (no real network)")
    return _guard["orig"](host, *a, **kw)


def setUpModule():
    _guard["orig"] = socket.getaddrinfo
    socket.getaddrinfo = _guard_getaddrinfo


def tearDownModule():
    socket.getaddrinfo = _guard["orig"]


class FakeClock(object):
    def __init__(self, now=T0):
        self.t, self.m, self.sleeps = now, 1000.0, []

    def now(self):
        return self.t

    def monotonic(self):
        return self.m

    def sleep(self, s):
        self.sleeps.append(s)
        self.m += s
        self.t += _dt.timedelta(seconds=s)


class FixedRng(object):
    def uniform(self, a, b):
        return a


def shipped_ref():
    return licence_config.provider_ref()


class Identifiers(unittest.TestCase):
    def test_values_are_the_owners(self):
        self.assertEqual((licence_config.ORGANIZATION_ID, licence_config.BENEFIT_ID), (ORG, BENEFIT))
        self.assertEqual(shipped_ref(), {"organization_id": ORG, "benefit_id": BENEFIT})
        self.assertEqual(licence_config.BASE_URL, polar.PRODUCTION)   # the endpoint did not change
        for v in (ORG, BENEFIT):
            self.assertTrue(polar._UUID.match(v), v)
            self.assertEqual(v[14], "4", v)          # uuid4, as Polar's schema says
            self.assertIn(v[19], "89ab", v)

    def test_identifiers_are_constants_only(self):
        """FP J-48: no input and no environment variable changes them; they appear in licence_config.py only."""
        for fn in sorted(os.listdir(os.path.join(ACTION, "wrapper"))):
            if fn.endswith(".py") and fn != "licence_config.py":
                with open(os.path.join(ACTION, "wrapper", fn), encoding="utf-8") as fh:
                    src = fh.read()
                self.assertNotIn(ORG, src, fn)
                self.assertNotIn(BENEFIT, src, fn)
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            yml = fh.read()
        self.assertNotIn(ORG, yml)
        self.assertNotIn(BENEFIT, yml)


class Adapter(unittest.TestCase):
    """The shipped identifiers through wrapper.licence.run, against the fake (registry mode)."""

    def setUp(self):
        self.fake = F.FakePolar()
        self.fake.registry = {}
        self.adapter = polar.PolarAdapter(self.fake.base)
        self.blocked0 = len(_guard["blocked"])

    def tearDown(self):
        self.fake.close()
        self.assertEqual(len(_guard["blocked"]), self.blocked0)

    def issue(self, name, org=ORG, benefit=BENEFIT, behaviour=("200", F.FAR_EXPIRY), answer_benefit=None):
        k = F.key("t11-" + name)
        self.fake.registry[k] = (org, benefit) if answer_benefit is None else (org, benefit, answer_benefit)
        self.fake.behaviours[k] = behaviour
        return k

    def run_licence(self, k):
        with tempfile.TemporaryDirectory() as d:
            doc, save = L.run(k, d, "", self.adapter, shipped_ref(), FakeClock(), FixedRng())
        return doc, save

    def test_request_carries_both_identifiers(self):
        k = self.issue("sent")
        res = LV.validate(LV.Request(k, shipped_ref(), 5), self.adapter)
        self.assertEqual(res.outcome, LV.VALID)
        self.assertEqual(len(self.fake.requests), 1)
        body = json.loads(self.fake.requests[0]["body"].decode("utf-8"))
        self.assertEqual(body, {"key": k, "organization_id": ORG, "benefit_id": BENEFIT})
        self.assertEqual((self.fake.requests[0]["method"], self.fake.requests[0]["path"]), ("POST", polar.PATH))

    def test_matching_key_opens_the_paid_features(self):
        doc, save = self.run_licence(self.issue("match"))
        self.assertEqual(doc["state"], "PAID_VERIFIED")
        self.assertEqual(LS.mode(doc), "paid")
        self.assertTrue(save)

    def test_key_of_another_organisation_stays_free(self):
        """O-1: a key of another Polar organisation (e.g. FlagParity's) is not found in RepoGrant's: 404."""
        doc, save = self.run_licence(self.issue("other-org", org=OTHER_ORG))
        self.assertEqual((doc["state"], LS.mode(doc)), ("FREE_INVALID", "free"))
        self.assertEqual(self.fake.statuses(F.key("t11-other-org")), [404])

    def test_key_of_another_benefit_stays_free(self):
        """A key of RepoGrant's organisation but another benefit is not found for RepoGrant's benefit: 404."""
        doc, save = self.run_licence(self.issue("other-benefit", benefit=OTHER_BENEFIT))
        self.assertEqual((doc["state"], LS.mode(doc)), ("FREE_INVALID", "free"))

    def test_unknown_key_stays_free(self):
        """The defect P-1 closes: before T-11 this key gave PAID_UNVERIFIED (action_side) without any request."""
        k = F.key("t11-unknown")
        doc, save = self.run_licence(k)
        self.assertEqual((doc["state"], LS.mode(doc)), ("FREE_INVALID", "free"))
        self.assertEqual(self.fake.statuses(k), [404])
        with tempfile.TemporaryDirectory() as d:   # the pre-T-11 contrast: unset identifiers, no request, paid
            before, _ = L.run(k, d, "", self.adapter, {"organization_id": None, "benefit_id": None}, FakeClock(),
                              FixedRng())
        self.assertEqual((before["state"], before["unverified_cause"]), ("PAID_UNVERIFIED", "action_side"))
        self.assertEqual(self.fake.statuses(k), [404])

    # -- the fail-open courtesy (design §2.1 / §2.5 row 9), unchanged ------------------------------------------------
    def test_no_answer_still_fails_open(self):
        k = self.issue("5xx", behaviour=("status", 503))
        doc, save = self.run_licence(k)
        self.assertEqual((doc["state"], doc["unverified_cause"], save), ("PAID_UNVERIFIED", "no_answer", False))
        self.assertEqual(self.fake.statuses(k), [503, 503, 503])

    def test_unreachable_service_still_fails_open(self):
        dead = F.FakePolar()
        base = dead.base
        dead.close()
        with tempfile.TemporaryDirectory() as d:
            doc, save = L.run(F.key("t11-dead"), d, "", polar.PolarAdapter(base), shipped_ref(), FakeClock(),
                              FixedRng())
        self.assertEqual((doc["state"], doc["unverified_cause"]), ("PAID_UNVERIFIED", "no_answer"))

    def test_unreadable_answer_still_fails_open(self):
        """Design §2 (R-12): a 200 that names another benefit is MISCONFIGURED -> PAID_UNVERIFIED (action_side).
        Not changed by T-11 (Polar documents a 404 for this case; see BUSINESS-T10PREP-T11-REPORT.md)."""
        k = self.issue("answer-other-benefit", answer_benefit=OTHER_BENEFIT)
        doc, save = self.run_licence(k)
        self.assertEqual((doc["state"], doc["unverified_cause"]), ("PAID_UNVERIFIED", "action_side"))

    def test_rate_limited_still_fails_open(self):
        k = self.issue("429", behaviour=("429", 1))
        doc, save = self.run_licence(k)
        self.assertEqual((doc["state"], doc["unverified_cause"]), ("PAID_UNVERIFIED", "no_answer"))


@unittest.skipIf(PY is None, "python3.12 not found")
class ActionRuns(unittest.TestCase):
    """action.yml end to end (tests/run_local.py), the shipped identifiers, BASE_URL pointed at the fake."""

    @classmethod
    def setUpClass(cls):
        cls.fake = F.FakePolar()
        cls.fake.registry = {}
        parent = tempfile.mkdtemp(prefix="rg-action-t11-")
        H.TEMP_DIRS.append(parent)
        cls.copy = H.make_base_url_copy(parent, cls.fake.base)
        cls.ws = B1.workspace(trees.DEMO)

    @classmethod
    def tearDownClass(cls):
        cls.fake.close()

    def act(self, k):
        return run_local.run(self.ws, PY, {}, licence_key=k, action_dir=self.copy, cache_store=H.new_store())

    def issue(self, name, org=ORG, benefit=BENEFIT, behaviour=("200", F.FAR_EXPIRY)):
        k = F.key("t11-run-" + name)
        self.fake.registry[k] = (org, benefit)
        self.fake.behaviours[k] = behaviour
        return k

    def test_copy_differs_in_the_base_url_line_only(self):
        self.assertEqual(H.copy_differences(self.copy), [H.CONFIG_NAME])
        with open(os.path.join(ACTION, H.CONFIG_NAME), encoding="utf-8") as fh:
            ours = fh.read().splitlines()
        with open(os.path.join(self.copy, H.CONFIG_NAME), encoding="utf-8") as fh:
            theirs = fh.read().splitlines()
        self.assertEqual(len(ours), len(theirs))
        diff = [(a, b) for a, b in zip(ours, theirs) if a != b]
        self.assertEqual(len(diff), 1)
        self.assertEqual(diff[0][0], H.PROD_BASE_LINE.rstrip("\n"))

    def test_matching_key_runs_paid_and_sends_both_identifiers(self):
        k = self.issue("match")
        rep = self.act(k)
        self.assertEqual(rep["outputs"]["licence-state"], "PAID_VERIFIED")
        self.assertTrue(rep["outputs"]["sarif-path"])
        sent = [r["sent"] for r in self.fake.requests if r.get("key") == k]
        self.assertEqual(sent, [{"organization_id": ORG, "benefit_id": BENEFIT}])

    def test_non_matching_keys_run_free(self):
        for name, org, benefit in (("other-org", OTHER_ORG, BENEFIT), ("other-benefit", ORG, OTHER_BENEFIT),
                                   ("unknown", None, None)):
            with self.subTest(name):
                k = self.issue(name, org, benefit) if org else F.key("t11-run-unknown")
                rep = self.act(k)
                self.assertEqual(rep["outputs"]["licence-state"], "FREE_INVALID")
                self.assertFalse(rep["outputs"].get("sarif-path"))
                self.assertFalse(rep["outputs"].get("gate"))
                self.assertEqual(rep["exit_code"], 0)
                self.assertEqual(self.fake.statuses(k), [404])

    def test_no_answer_still_runs_paid(self):
        k = self.issue("5xx", behaviour=("status", 503))
        rep = self.act(k)
        self.assertEqual(rep["outputs"]["licence-state"], "PAID_UNVERIFIED")
        self.assertTrue(rep["outputs"]["sarif-path"])

    def test_shipped_action_is_never_run_with_a_key(self):
        with self.assertRaises(ValueError):
            run_local.run(self.ws, PY, {}, licence_key=F.key("t11-shipped"))
        self.assertEqual([r for r in self.fake.requests if r.get("key") == F.key("t11-shipped")], [])


class Detector(unittest.TestCase):
    """The detector is unchanged by T-11: vendor/ matches MANIFEST.json byte for byte and the pre-T-11 tree."""

    def test_vendor_matches_manifest(self):
        vendor = os.path.join(ACTION, "vendor")
        with open(os.path.join(vendor, "MANIFEST.json"), encoding="utf-8") as fh:
            man = json.load(fh)
        files = man["files"]
        self.assertTrue(files)
        for f in files:
            with open(os.path.join(vendor, f["path"]), "rb") as fh:
                data = fh.read()
            self.assertEqual(hashlib.sha256(data).hexdigest(), f["sha256"], f["path"])
            self.assertEqual(len(data), f["bytes"], f["path"])

    def test_vendor_tree_unchanged(self):
        vendor = os.path.join(ACTION, "vendor")
        lines = []
        for d, dirs, fs in os.walk(vendor):
            dirs[:] = sorted(x for x in dirs if x != "__pycache__")
            for f in sorted(fs):
                p = os.path.join(d, f)
                with open(p, "rb") as fh:
                    lines.append("%s\0%s\n" % (os.path.relpath(p, vendor), hashlib.sha256(fh.read()).hexdigest()))
        got = hashlib.sha256("".join(sorted(lines)).encode()).hexdigest()
        self.assertEqual(got, VENDOR_TREE_SHA256)


if __name__ == "__main__":
    unittest.main()
