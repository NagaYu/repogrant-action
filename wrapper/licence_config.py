"""The MoR constants the Action is built with (BUSINESS-PHASE1-DESIGN.md §2.1, §2.2; T-4, T-5).

Provenance (R-19): copied from FlagParity `../FlagBound/action/wrapper/licence_config.py` at commit
5a4903f9f12269b83873f718ecd722eb9110f5f5 (file sha256
631885fd3d86444cdcc6205074d31af61748488f1c909cf77ac1d286eed9136c) and adapted for RepoGrant: this docstring and the
task numbers. The code is unchanged but for the two identifiers (RepoGrant's own since T-11).
R-19 pin (RepoGrant BR-53): compared with FlagParity's file at commit d92a8cc99b60faeb39349f2e9b88e4bba6814157
(file sha256 3893f2a95805f1b85980e069193f4e7911d08b6e41df60208b28529b91008243), where FlagParity holds
its own identifiers (set by its T-9, BZ-11).

This module is the only place the verification endpoint and the public Polar identifiers are set. They are
constants of the build: no Action input and no environment variable changes them (FP J-48). The only endpoint
wired in is Polar production; the sandbox is T-10 (needs C1).

ORGANIZATION_ID and BENEFIT_ID are RepoGrant's own (O-1: a Polar organisation separate from FlagParity's, and the
benefit_id is always sent). They are public identifiers (§2.2), not secrets: they ship inside the public Action.
Set by T-11 (2026-11-30) from the owner's Polar organisation and the RepoGrant product's License Keys benefit,
created 2026-11-30 (P-1 / RG J-37 closed; DECISIONS.md BR-49). Before T-11 they were None, the adapter refused to
send any request (MISCONFIGURED / config_organization_id) and any non-empty key opened the paid tier
(PAID_UNVERIFIED, fail-open). Now a key that Polar does not find for this organisation and benefit is INVALID.

The local tests run a copy of the Action in which this one file is replaced (base URL = a fake server on
127.0.0.1, test identifiers); the tests check that the copy differs from this tree in this file only.
tests/test_t11.py also runs a copy in which only BASE_URL is changed, so the identifiers above are the ones sent.
"""
from . import polar

PROVIDER = polar.PROVIDER
BASE_URL = polar.PRODUCTION
ORGANIZATION_ID = "4fc576d3-b9c5-42de-b028-d3b2dc5a03ce"  # T-11 (2026-11-30)
BENEFIT_ID = "5ca9d4b8-ef7f-410d-8a32-cb70b8174545"       # T-11 (2026-11-30)


def adapter():
    return polar.PolarAdapter(BASE_URL)


def provider_ref():
    return {"organization_id": ORGANIZATION_ID, "benefit_id": BENEFIT_ID}
