"""FlagParity's J-78, synced into RepoGrant (DECISIONS.md BR-52; FlagParity BZ-13, FlagBound commit d92a8cc).

Not RepoGrant's own J-78 (RepoGrant's J-78 is build 5's size limit, BR-23): the J number here is FlagParity's.

A 429 whose Retry-After is longer than the time left in the 30 s budget ends the verification at once: no wait, no
further request. Polar's 429 has an empty body and `Retry-After: 60`, and locks the IP out for about 60 s (measured
by FlagParity in the Polar sandbox, 2026-11-30, BZ-12), so a retry inside the budget could only get 429 again;
before the rule a run spent about 23 s on that and still ended PAID_UNVERIFIED. The state is unchanged (design §2.5
row 9, fail-open); only the waiting goes. Retry-After within the time left, 429 without Retry-After, 5xx and
timeouts are handled as before.

Polar is a fake server on 127.0.0.1 (tests/polar_fake.py, behaviour ("lockout", 60)); name resolution of anything
but loopback is blocked in this process.
"""
import os
import socket
import sys
import time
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
from test_build3 import R, T5XX, VALID_FAR, FakeClock, FixedRng, Script, decide  # noqa: E402
from wrapper import licence as L, licence_verify as LV, polar  # noqa: E402

PY = B1.PY
LOOPBACK = ("127.0.0.1", "localhost", "::1")
_guard = {"orig": None, "blocked": []}


def _guard_getaddrinfo(host, *a, **kw):
    h = host.decode() if isinstance(host, bytes) else host
    if h not in LOOPBACK:
        _guard["blocked"].append(h)
        raise socket.gaierror(socket.EAI_NONAME, "blocked by the J-78 test guard (no real network)")
    return _guard["orig"](host, *a, **kw)


def setUpModule():
    _guard["orig"] = socket.getaddrinfo
    socket.getaddrinfo = _guard_getaddrinfo


def tearDownModule():
    socket.getaddrinfo = _guard["orig"]
    H.cleanup()
    B1.tearDownModule()


def r429(ra):
    return R(LV.TRANSIENT, "http_429", retry_after_s=ra)


def run_script(results, rng=None, cost=0.1):
    clock = FakeClock()
    script = Script(clock, results, cost)
    start = clock.monotonic()
    res, attempts = L.verify_with_retries(script, clock, rng or FixedRng(0.0))
    return res, script, clock, clock.monotonic() - start, attempts


class FpJ78Retries(unittest.TestCase):
    """verify_with_retries on a fake clock (no waiting)."""

    def test_lockout_on_first_attempt_stops_at_once(self):
        """The measured case: Retry-After 60 on the first request -> one request, no wait, TRANSIENT http_429."""
        for ra in (60.0, 58.0, 30.0, 29.95):
            with self.subTest(retry_after=ra):
                res, s, c, spent, attempts = run_script([r429(ra), VALID_FAR], FixedRng(2.0))
                self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "http_429"))
                self.assertEqual((len(s.timeouts), c.sleeps), (1, []))
                self.assertEqual([a[0] for a in attempts], ["http_429"])
                self.assertAlmostEqual(spent, 0.1)

    def test_retry_after_within_the_budget_is_still_followed(self):
        """Not longer than the time left (about 29.9 s after a 0.1 s request): the §2.3 wait as before, capped at
        10 s, plus the jitter."""
        for ra, want in ((29.85, 12.0), (20.0, 12.0), (10.0, 12.0), (3.0, 5.0), (0.0, 2.0)):
            with self.subTest(retry_after=ra):
                res, s, c, _, _ = run_script([r429(ra), VALID_FAR], FixedRng(2.0))
                self.assertEqual((res, c.sleeps), (VALID_FAR, [want]))

    def test_compared_with_the_time_left_at_that_attempt(self):
        """After a 5xx (1 s back-off) the time left is 30 - 0.1 - 1 - 0.1 = 28.8: Retry-After 29 stops, 28 waits."""
        res, s, c, _, attempts = run_script([T5XX, r429(29.0), VALID_FAR], FixedRng(0.0))
        self.assertEqual(([a[0] for a in attempts], c.sleeps), (["http_5xx", "http_429"], [1.0]))
        self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "http_429"))
        res, s, c, _, attempts = run_script([T5XX, r429(28.0), VALID_FAR], FixedRng(0.0))
        self.assertEqual((res, c.sleeps), (VALID_FAR, [1.0, 10.0]))

    def test_429_without_retry_after_5xx_and_timeout_unchanged(self):
        res, s, c, _, _ = run_script([R(LV.TRANSIENT, "http_429"), VALID_FAR], FixedRng(2.0))
        self.assertEqual((res, c.sleeps), (VALID_FAR, [1.0]))          # no Retry-After: back-off (J-60)
        res, s, c, _, _ = run_script([T5XX, T5XX, VALID_FAR])
        self.assertEqual((res, c.sleeps), (VALID_FAR, [1.0, 2.0]))
        res, s, c, spent, _ = run_script([R(LV.TRANSIENT, "timeout")] * 3)
        self.assertEqual((s.timeouts, c.sleeps), ([10.0, 10.0, 7.0], [1.0, 2.0]))
        self.assertAlmostEqual(spent, 30.0)

    def test_state_is_unchanged_paid_unverified(self):
        """§2.5 row 9 (fail-open): no record -> PAID_UNVERIFIED / no_answer, nothing saved, one attempt."""
        d, s, c = decide(None, [r429(60.0), VALID_FAR])
        self.assertEqual((d.doc["state"], d.row, d.record), ("PAID_UNVERIFIED", 9, None))
        self.assertEqual(d.doc["unverified_cause"], "no_answer")
        self.assertEqual((len(s.timeouts), c.sleeps), (1, []))


class FpJ78Adapter(unittest.TestCase):
    """The adapter reads Polar's measured 429 shape (empty body, Retry-After: 60) as TRANSIENT http_429 / 60 s."""

    def test_measured_429_shape(self):
        srv = F.FakePolar()
        try:
            k = F.key("fp-j78-adapter")
            srv.behaviours[k] = ("lockout", 60)
            ref = {"organization_id": F.ORG, "benefit_id": F.BENEFIT}
            res = LV.validate(LV.Request(k, ref, 5.0), polar.PolarAdapter(srv.base))
            self.assertEqual((res.outcome, res.detail), (LV.TRANSIENT, "http_429"))
            self.assertAlmostEqual(res.retry_after_s, 60.0, delta=1.0)
            self.assertNotIn(k, repr(res))
        finally:
            srv.close()
        self.assertEqual(_guard["blocked"], [])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class FpJ78Action(unittest.TestCase):
    """The whole Action (tests/run_local.py on the test copy) against ("lockout", 60)."""

    def test_lockout_run(self):
        srv = H.server()
        k = H.key("fp-j78-lockout")
        srv.behaviours[k] = ("lockout", 60)
        ws = B1.workspace(trees.DEMO)
        t = time.monotonic()
        rep = run_local.run(ws, PY, {}, licence_key=k, action_dir=H.action_copy(), cache_store=H.new_store())
        wall = time.monotonic() - t
        self.assertEqual(rep["outputs"]["licence-state"], "PAID_UNVERIFIED")
        self.assertEqual(srv.statuses(k), [429])          # one request; before the rule: three over about 23 s
        self.assertLess(wall, 15.0)                       # no 10 s + jitter waits
        self.assertEqual([e for e in rep["cache_events"] if e["op"] == "save"], [])
        self.assertTrue(any("could not verify the licence key" in a["message"] for a in rep["annotations"]))
        self.assertNotIn(k, repr(rep))


if __name__ == "__main__":
    unittest.main()
