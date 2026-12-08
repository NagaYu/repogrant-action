"""repogrant.licence-state/v1: the result of step ① licence (BUSINESS-PHASE1-DESIGN.md §1.1 ①, §2.5, §2.7).

Provenance (R-19): copied from FlagParity `../FlagBound/action/wrapper/licence_state.py` at commit 5a4903f9f12269b83873f718ecd722eb9110f5f5
(file sha256 82ebbb927804527678258be15045d0be2c5a5d7dccdbe64aecae7985ff41c3be) and adapted for RepoGrant: the schema name.
R-19 pin (RepoGrant BR-53): compared with FlagParity's file at commit d92a8cc99b60faeb39349f2e9b88e4bba6814157
(file sha256 82ebbb927804527678258be15045d0be2c5a5d7dccdbe64aecae7985ff41c3be); this file is unchanged there.
Section numbers (§2.x) and J-numbers up to J-61 below are FlagParity's design and decisions, which
RepoGrant's BUSINESS-PHASE1-DESIGN.md §2 inherits; RepoGrant's own are marked "RG".

Written by the licence step (wrapper.licence, T-5) to the run's work directory as licence.json and read by ④ render
(RG: select and render get the tier as their `--tier` argument, from the licence step's output, and check it against
this file). The verdict JSON never holds any of it (I-2).

Fields (§2.7 allows the state, the expiry date and the first 8 hex digits of the key hash; J-2, J-16, J-59):
  {"schema": "repogrant.licence-state/v1",
   "state": <one of STATES>,
   "expires_at": <"YYYY-MM-DDTHH:MM:SSZ"> | null,
   "key_hash_prefix": <8 lowercase hex> | null,
   "expiry_notice_days": <int 0..30> | null,     # J-16: whole days left when the expiry is at most 30 days away
   "unverified_cause": "no_answer" | "action_side" | null}   # J-59: this run asked the MoR and got no answer

RG addition (RG J-84, BR-39; not in FlagParity's file): grace_end, moved here from render.py so that no wrapper module
outside the five licence ones imports datetime. It is date arithmetic on licence.json's expires_at only (no clock is
read). It and its `import datetime` are the only code that differs from FlagParity's (tests/test_build3.py T4Copy).
"""
import datetime as _dt
import re

SCHEMA = "repogrant.licence-state/v1"
FREE_STATES = ("FREE_NO_KEY", "FREE_INVALID", "FREE_EXPIRED")
PAID_STATES = ("PAID_CACHED", "PAID_VERIFIED", "PAID_EXPIRY_GRACE", "PAID_UNVERIFIED")
STATES = FREE_STATES + PAID_STATES
GRACE_DAYS = 14          # §2.5 rows 5, 7, 8
NOTICE_DAYS = 30         # §2.5 "期限の 30 日前から、要約に予告を出す"
CAUSES = ("no_answer", "action_side")
FIELDS = ("schema", "state", "expires_at", "key_hash_prefix", "expiry_notice_days", "unverified_cause")

_ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_HEX8 = re.compile(r"^[0-9a-f]{8}$")


class LicenceStateError(ValueError):
    pass


def validate(doc):
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise LicenceStateError("licence state: schema is not %s" % SCHEMA)
    extra = set(doc) - set(FIELDS)
    if extra:
        raise LicenceStateError("licence state: unexpected field(s) %s" % ", ".join(sorted(extra)))
    if doc.get("state") not in STATES:
        raise LicenceStateError("licence state: unknown state")
    exp = doc.get("expires_at")
    if exp is not None and not (isinstance(exp, str) and _ISO_UTC.match(exp)):
        raise LicenceStateError("licence state: expires_at must be null or an ISO-8601 UTC time")
    kh = doc.get("key_hash_prefix")
    if kh is not None and not (isinstance(kh, str) and _HEX8.match(kh)):
        raise LicenceStateError("licence state: key_hash_prefix must be null or 8 lowercase hex digits")
    nd = doc.get("expiry_notice_days")
    if nd is not None and (isinstance(nd, bool) or not isinstance(nd, int) or not 0 <= nd <= NOTICE_DAYS):
        raise LicenceStateError("licence state: expiry_notice_days must be null or 0..%d" % NOTICE_DAYS)
    cause = doc.get("unverified_cause")
    if cause is not None and cause not in CAUSES:
        raise LicenceStateError("licence state: unknown unverified_cause")
    return make(doc["state"], exp, kh, nd, cause)


def make(state, expires_at=None, key_hash_prefix=None, expiry_notice_days=None, unverified_cause=None):
    return {"schema": SCHEMA, "state": state, "expires_at": expires_at, "key_hash_prefix": key_hash_prefix,
            "expiry_notice_days": expiry_notice_days, "unverified_cause": unverified_cause}


def mode(doc):
    return "paid" if doc["state"] in PAID_STATES else "free"


def free_no_key():
    return make("FREE_NO_KEY")


def grace_end(expires_at):
    """RG (J-84): expires_at + GRACE_DAYS as a date, "YYYY-MM-DD" (the band's "until"). No clock is read here."""
    t = _dt.datetime.strptime(expires_at, "%Y-%m-%dT%H:%M:%SZ") + _dt.timedelta(days=GRACE_DAYS)
    return t.strftime("%Y-%m-%d")
