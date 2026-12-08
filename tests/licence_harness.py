"""Licence material for running action.yml locally (T-5): the fake Polar server (polar_fake), a copy of the Action
whose wrapper/licence_config.py points at it, and cache entries seeded into a run_local cache store. Every licence
state of the Action-level tests is made from these only. Adapted from FlagParity's tests/licence_harness.py
(commit 5a4903f).

  scenario(name) -> {"licence_key", "action_dir", "cache_store"}   keyword arguments for run_local.run

The copy of the Action differs from action/ in wrapper/licence_config.py only (copy_differences()). The shipped
file keeps the Polar production endpoint; since T-11 (2026-11-30) it holds RepoGrant's own identifiers (P-1 / RG
J-37 closed). make_base_url_copy() makes a copy whose licence_config.py differs in its BASE_URL line only, so that
the shipped identifiers are the ones sent (tests/test_t11.py).
"""
import datetime as _dt
import filecmp
import json
import os
import shutil
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(TESTS)
sys.path.insert(0, ACTION)
sys.path.insert(0, TESTS)
import polar_fake as F  # noqa: E402
import run_local  # noqa: E402
from wrapper import licence as L  # noqa: E402

PROVIDER = "polar"
UTC = _dt.timezone.utc
TEMP_DIRS = []
_state = {"server": None, "copy": None}
key = F.key


def now():
    return _dt.datetime.now(UTC).replace(microsecond=0)


def iso(t):
    return L.fmt(t)


def khash(k):
    return L.key_hash(PROVIDER, F.ORG, L.normalise_key(k))


def server():
    if _state["server"] is None:
        _state["server"] = F.FakePolar()
    return _state["server"]


# ------------------------------------------------------------------------------------------ the Action copy
CONFIG_NAME = os.path.join("wrapper", "licence_config.py")
TEST_CONFIG = '''"""TEST COPY of wrapper/licence_config.py (written by tests/licence_harness.py; never shipped)."""
from . import polar

PROVIDER = polar.PROVIDER
BASE_URL = %r
ORGANIZATION_ID = %r
BENEFIT_ID = %r


def adapter():
    return polar.PolarAdapter(BASE_URL)


def provider_ref():
    return {"organization_id": ORGANIZATION_ID, "benefit_id": BENEFIT_ID}
'''


def make_copy(dst_parent, base_url=None):
    dst = os.path.join(dst_parent, "action")
    shutil.copytree(ACTION, dst, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    with open(os.path.join(dst, CONFIG_NAME), "w", encoding="utf-8") as fh:
        fh.write(TEST_CONFIG % (base_url or server().base, F.ORG, F.BENEFIT))
    return dst


PROD_BASE_LINE = "BASE_URL = polar.PRODUCTION\n"


def make_base_url_copy(dst_parent, base_url):
    """A copy of the Action whose wrapper/licence_config.py differs from the shipped one in the BASE_URL line only
    (T-11: the shipped organization_id / benefit_id are kept and sent)."""
    dst = os.path.join(dst_parent, "action")
    shutil.copytree(ACTION, dst, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    p = os.path.join(dst, CONFIG_NAME)
    with open(p, encoding="utf-8") as fh:
        src = fh.read()
    assert src.count(PROD_BASE_LINE) == 1, "licence_config.py: BASE_URL line not found"
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(src.replace(PROD_BASE_LINE, "BASE_URL = %r  # TEST COPY: the only changed line\n" % base_url))
    return dst


def action_copy():
    if _state["copy"] is None:
        d = tempfile.mkdtemp(prefix="rg-action-copy-")
        TEMP_DIRS.append(d)
        _state["copy"] = make_copy(d)
    return _state["copy"]


def copy_differences(copy):
    diffs = []
    for d, dirs, files in os.walk(ACTION):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", "tests")]
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), ACTION)
            other = os.path.join(copy, rel)
            if not os.path.isfile(other) or not filecmp.cmp(os.path.join(d, f), other, shallow=False):
                diffs.append(rel)
    for d, dirs, files in os.walk(copy):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), copy)
            if not os.path.isfile(os.path.join(ACTION, rel)):
                diffs.append(rel)
    return sorted(set(diffs))


# ------------------------------------------------------------------------------------------ cache material
def record(k, state, outcome, checked_at, last_valid_at, expires_at):
    return {"schema": L.CACHE_SCHEMA, "key_hash": khash(k), "provider": PROVIDER, "state": state, "outcome": outcome,
            "checked_at": iso(checked_at), "last_valid_at": last_valid_at and iso(last_valid_at),
            "expires_at": expires_at if (expires_at is None or isinstance(expires_at, str)) else iso(expires_at)}


def new_store():
    d = tempfile.mkdtemp(prefix="rg-cache-store-")
    TEMP_DIRS.append(d)
    return d


def seed(store, k, rec, day=None, raw=None):
    """Put a record under the cache key of `day` (default: yesterday, so today's restore matches by prefix)."""
    day = day or (now() - _dt.timedelta(days=1))
    primary, _ = L.cache_keys(khash(k), day)
    data = raw if raw is not None else (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode()
    run_local.seed_cache(store, primary, {L.RECORD_NAME: data}, time.time_ns())
    return primary


def _days(n):
    return now() + _dt.timedelta(days=n)


def _hours(n):
    return now() + _dt.timedelta(hours=n)


def scenario(name):
    """The material for one licence state (§2.5). A fresh cache store every call."""
    srv, store = server(), new_store()
    k = key(name)
    if name == "row4":
        srv.behaviours[k] = ("200", F.FAR_EXPIRY)
    elif name == "row2":
        srv.behaviours[k] = ("status", 500)  # must not be asked
        seed(store, k, record(k, "PAID_VERIFIED", "VALID", _hours(-1), _hours(-1), F.FAR_EXPIRY))
    elif name == "row5-invalid-grace":
        srv.behaviours[k] = ("404",)
        seed(store, k, record(k, "PAID_VERIFIED", "VALID", _days(-5), _days(-5), _days(-3)))
    elif name == "row5-invalid-expired":
        srv.behaviours[k] = ("404",)
        seed(store, k, record(k, "PAID_VERIFIED", "VALID", _days(-30), _days(-30), _days(-20)))
    elif name == "row9-transient":
        srv.behaviours[k] = ("status", 503)
    elif name == "row6":
        srv.behaviours[k] = ("404",)
    elif name == "row3-invalid":
        srv.behaviours[k] = ("200", F.FAR_EXPIRY)  # must not be asked
        seed(store, k, record(k, "FREE_INVALID", "INVALID", _hours(-1), None, None), day=now())
    elif name == "row3-expired":
        srv.behaviours[k] = ("200", F.FAR_EXPIRY)  # must not be asked
        seed(store, k, record(k, "FREE_EXPIRED", "INVALID", _hours(-1), _days(-40), _days(-20)), day=now())
    elif name == "row5-valid-grace":
        srv.behaviours[k] = ("200", iso(_days(-3)))
    elif name == "row5-valid-expired":
        srv.behaviours[k] = ("200", iso(_days(-20)))
    elif name == "row7":
        srv.behaviours[k] = ("status", 503)
        seed(store, k, record(k, "PAID_VERIFIED", "VALID", _days(-30), _days(-30), _days(-20)))
    elif name == "row8":
        srv.behaviours[k] = ("status", 503)
        seed(store, k, record(k, "PAID_VERIFIED", "VALID", _days(-5), _days(-5), _days(-3)))
    elif name == "row9-misconfigured":
        srv.behaviours[k] = ("status", 422)
    elif name == "notice":
        srv.behaviours[k] = ("200", iso(_days(10) + _dt.timedelta(hours=1)))
    elif name.startswith("paid-"):          # any other paid-verified key (one per test)
        srv.behaviours[k] = ("200", F.FAR_EXPIRY)
    else:
        raise KeyError(name)
    return {"licence_key": k, "action_dir": action_copy(), "cache_store": store}


def cleanup():
    for d in TEMP_DIRS + run_local.TEMP_DIRS:
        shutil.rmtree(d, ignore_errors=True)
    del TEMP_DIRS[:]
    del run_local.TEMP_DIRS[:]
    _state["copy"] = None
