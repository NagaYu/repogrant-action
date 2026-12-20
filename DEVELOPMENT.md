# RepoGrant Action — developer notes

RepoGrant Action v1.0.0, published 2026-12-08 at <https://github.com/NagaYu/repogrant-action>. Current release:
`v1.0.2` (2026-12-20, wrapper fixes: a tree with no verdict counts against the gate, files linked out of the tree
are not read, `out-dir` does not pass through links, a line break in an output keeps the exit code; README "Changes
in v1.0.2"). Licence keys on sale since `v1.0.1` (2026-12-08: the purchase link and the support address). The design
and test records named below (`BUSINESS-*.md`, `DECISIONS.md`, `reports/`, and the T-n, J-n, P-n, R-n and BR-n numbers)
are kept in the private development repository and are not part of this repository.

The customer-facing documents are `README.md` (use), `EULA.md` (free tier), `LICENSE-PAID-TERMS.md`
(paid licence) and `SURFACES.md` (frozen surfaces). `tests/test_build7.py` checks their numbers, defaults, state names
and input names against `action.yml` and `wrapper/`, and their surface tables against the bundled detector. Until this
file was split out (build 7), these notes were `README.md`.

## Layout

| Path | What |
|---|---|
| `action.yml` | composite; steps py (`actions/setup-python`, SHA-pinned, 3.12) → init → licence-prep → cache-restore (`actions/cache/restore`) → licence → cache-save (`actions/cache/save`) → select → detect → render → cleanup. The tier given to select and render is the licence step's `tier` output |
| `vendor/repogrant/**` | the detector, byte for byte from `NagaYu/repogrant` main `2da116d` (16 files, unchanged) |
| `vendor/LICENSE`, `vendor/SEMANTICS.md` | record copies from the same commit (not used at run time) |
| `vendor/MANIFEST.json` | per file: path, source path, git blob SHA-1, sha256, bytes; plus repository, commit, tree |
| `wrapper/` | the wrapper (standard library only): `selection.py` ②, `detect.py` ③, `render.py` ④, `diff.py` (`repogrant.diff/v1`, the §4.3 order table — a proposal with no source), `diff_render.py`, `org.py` (`repogrant.org-scan/v1`), `org_render.py`, `sarif.py`, `junit.py`, `gate.py` (scan, diff and org gates, exit codes), `identity.py`, `vendor_check.py`, `gh.py`, `workdir.py`, `__main__.py`; and ①, copied from FlagParity (commit `5a4903f`, R-19): `licence.py`, `licence_state.py`, `licence_verify.py`, `polar.py`, `licence_config.py` (endpoint and identifiers; identifiers set by T-11, 2026-11-30) |
| `tools/build_vendor.py` | rebuilds `vendor/` from a git checkout of the public repository. Never run by the Action |
| `tests/` | `test_build1.py` … `test_build7.py`, `test_t11.py` (T-11 identifiers), `test_fp_j78.py` (FlagParity's J-78 synced, BR-52: no retry into Polar's 60 s 429 lockout); `test_t10_tool.py` (the T-10 sandbox tool against the fake server, BR-55); `test_windows_stdio.py` (BR-59: the wrapper's steps under a stand-in for GitHub's Windows interpreter, cp1252 and CRLF, give the bytes of a normal run); `harness.py` (calls the entry directly, no licence step), `run_local.py` (runs the whole action.yml, emulating setup-python and actions/cache), `polar_fake.py` (fake Polar server on 127.0.0.1), `licence_harness.py`, `trees.py`, `corpus.py`, `schema_check.py`, `measure_t8.py` (measurement, not a test), `t10_sandbox_measure.py` (T-10: cases a-d against the Polar sandbox with the owner's fixture outside the repository, `--init-fixture` then `--out`; not a test); `test_launch.py` (the published wording: no pre-publication marker, the applicability sentences, the measured / not measured list, the 429 note, the OASIS notice; since `v1.0.1` the sales-start wording: the purchase link and the support address; since `v1.0.2` the current-release line and the "Changes in v1.0.2" section); `test_action_fix.py` (`v1.0.2`: a tree with no verdict counts against the gate, files linked out of the tree, `out-dir` through links, line breaks in step outputs); `fixtures/` (the OASIS SARIF 2.1.0 schema, unmodified, with OASIS's notice in `NOTICE-OASIS-SARIF.txt`) |
| `README.md`, `EULA.md`, `LICENSE-PAID-TERMS.md`, `SURFACES.md` | customer-facing documents (version 1.0, 2026-12-08; `EULA.md` version 1.1, 2026-12-11) |

## Commands

```bash
python3.12 -m unittest discover -s action/tests -v
```

```bash
python3.12 -m unittest discover -s action/tests -p test_build7.py -v
```

The entry (run from `action/`):

```
python3.12 -E -s -X utf8 -m wrapper init         --work DIR
python3.12 -E -s -X utf8 -m wrapper licence-prep --work DIR      # env RG_LICENCE_KEY, RUNNER_TEMP
python3.12 -E -s -X utf8 -m wrapper licence      --work DIR      # env RG_LICENCE_KEY, RG_CACHE_PATH, RG_CACHE_HIT
python3.12 -E -s -X utf8 -m wrapper select       --work DIR --tier free|paid
python3.12 -E -s -X utf8 -m wrapper detect       --work DIR
python3.12 -E -s -X utf8 -m wrapper render       --work DIR --tier free|paid
python3.12 -E -s -X utf8 -m wrapper cleanup      --work DIR      # env RG_CACHE_PATH
```

- The licence key reaches licence-prep and licence only (environment variable, never an argument). It is sent to
  Polar, hashed into the cache key (`repogrant-lic-v1-<sha256 prefix>-<UTC date>`) and the cache record, and nothing
  else. `licence.json` (`repogrant.licence-state/v1`) holds the state, the expiry, the first 8 hex digits of the hash,
  the notice days and the fail-open cause. The licence modules are imported in the licence steps only (BR-40).
- `--tier` is the only way to choose free or paid. When `licence.json` exists, select and render check that the tier
  is its mode; if not, they run free and record an internal error.
- Network and clock: licence-prep and licence only. The detector is started as
  `python3.12 -E -s -X utf8 -c <LAUNCHER> check <tree> --name=<name>` with `vendor/` as the working directory
  (`wrapper/detect.py`: the same as `-m repogrant`, with stdout's newline set to LF first; BR-59).
- `wrapper/licence_config.py` holds RepoGrant's Polar `organization_id` and `benefit_id` (T-11, 2026-11-30; P-1 /
  J-37 closed for the identifiers). Before T-11 they were unset and any non-empty key gave `PAID_UNVERIFIED`
  (fail-open). Now a key Polar answers with its documented 404 for (another organisation or another benefit) is
  `FREE_INVALID`; only no answer or an unreadable answer still fails open (`tests/test_t11.py`).
- Retries (design §2.3): at most 3 requests in 30 s; a 429 whose `Retry-After` is longer than the time left ends
  the verification at once (FlagParity's J-78, synced by BR-52). The state is unchanged (`PAID_UNVERIFIED`).

Exit codes (render step): 0 pass / free / internal error with `on-error: warn`; 1 paid gate hit (a tree with no
verdict counts when `fail-on` is not `none`: ACTION-AUDIT A-1, 2026-12-20), or free with
`on-licence-loss: fail` after the licence was lost (`FREE_INVALID`, `FREE_EXPIRED`); 2 paid input error or internal
error with `on-error: fail`. `mode: diff` and `mode: org` are described in `README.md` ("Modes"); the decisions behind
them are BR-16 to BR-20 and BR-26 to BR-29 (diff), BR-21 to BR-25 and BR-35 to BR-38 (org).

## Quarterly maintenance (T-12a; design §2.3, Gate 0 M3b)

**When:** the first week of January, April, July and October. Also whenever a customer reports that a vendor changed
something, or Polar announces an API change. **Who:** a session started by the owner; every step that publishes
(push, release, a message to FlagParity's side outside this project) needs the owner's approval. Nothing in this
procedure spends money.

Each run produces one record (see "Where records go") with a row per step below: what was read (URL, date), the
result, and "no change" or the change made.

### Q1. Re-check the surface documents

For each of the five tools in `SURFACES.md`:

1. For every quotation in `vendor/SEMANTICS.md` for that tool, fetch the URL given with it (read only) and check
   that the quoted text is still there. Record per quotation: `present`, `changed` (quote the new wording) or `gone`.
2. List the vendor's releases published since the capture date (read-only `gh api repos/<owner>/<repo>/releases`, or
   the vendor's change log where there are no releases). For each change that touches a surface file or a dimension,
   record it and decide its class with Q2.
3. Update the "Re-check" column of `SURFACES.md` (date and result) and the "Known changes after the freeze" column.
4. Copilot: only the instruction-file pages and the firewall page are in the surface. Copilot CLI changes are
   recorded under "outside the Copilot surface", never added to the surface within 1.x.

### Q2. When the frozen table changes (criteria)

| What was found | Class | What to do | Within 1.x? |
|---|---|---|---|
| Re-check result, a new release after the capture date, a quotation changed or gone after the capture date | informative | update the "Re-check" / "Known changes" columns only | yes; record it |
| A change dated **before** the capture date that the register does not have (as Codex v0.169.0) | register gap | a fix candidate (`LICENSE-PAID-TERMS.md` §7.1): owner decides; if fixed, follow Q3 | yes, as a fix (Q3) |
| The register and the detector disagree (as Gemini's egress, R-14) | disclosure | describe it in `SURFACES.md`; a detector change is Q3 | the disclosure yes; a change via Q3 |
| A wrong or missing finding within the surfaces | defect | Q3 | yes, as a fix |
| A new capture date, a file added to or removed from a surface definition, a new tool, Copilot beyond instruction files | **new freeze** | not a fix: a new major version under a new licence (`LICENSE-PAID-TERMS.md` §3.7, §7.4); owner decision | **no** |

The capture date (2026-11-20) and the surface definitions in `SURFACES.md`, `LICENSE-PAID-TERMS.md` Annex A and the
detector's parsers must stay equal; `tests/test_build7.py` fails if they do not.

### Q3. Raising the detector version (the public repository first, design §1.5)

The Action's verdict is the public command line's bytes (I-1), so the order is fixed:

1. The owner approves the change (a register gap, a defect, a disclosure resolved).
2. Make and test the change in the public repository `NagaYu/repogrant` (its own tests and bench). Pushing to its
   main is the owner's approval. Record the new commit's full SHA, tree SHA and the blob SHAs of `LICENSE` and
   `SEMANTICS.md`.
3. Rebuild `vendor/` from a checkout of that commit with `tools/build_vendor.py`; `vendor/MANIFEST.json` changes.
4. Update the test constants that pin the bundle (`tests/test_build1.py` `COMMIT`, `TREE`, `LICENSE_BLOB`,
   `SEMANTICS_BLOB`; the reference CLI copy the I-1 tests compare with) and the commit / blob in `SURFACES.md`.
5. If `TOOL_VERSION` or `REPORT_VERSION` changes, the verdict bytes change: check `diff.py`, `org.py`, `sarif.py`,
   `junit.py` and `render.py` against the new verdict shape (render rejects a `report_version` other than `1.0`).
6. If the change touches a surface definition, it is a new freeze (Q2), not a 1.x release.
7. Run the whole suite, update `README.md` / `SURFACES.md` / the terms where a statement changed, and release a 1.x
   patch of the Action (push and tag: owner approval).
8. Record it (below).

### Q4. Following Polar's API (C6, R-12)

The Action sends no `Polar-Version` header (it uses Polar's Current version) and reads only `status`, `benefit_id`
and `expires_at` from a 200; any other shape is `MISCONFIGURED` (fail-open), and a 404 is `INVALID` only with the
documented `ResourceNotFound` body.

| # | Step | Done when |
|---|---|---|
| 1 | Read Polar's API change log and versioning page; extract what a new version changes for `customer-portal/license-keys/validate` | for the 3 fields read, the 404 body, the request's required fields and the status codes: "no change" or the change, recorded |
| 2 | If something changed: add the new shape to the recorded responses (`tests/polar_fake.py`) and run the adapter tests (`tests/test_build3.py`) | both the old and the new shape give the expected outcome |
| 3 | In Polar's sandbox, validate a valid, a revoked and an expired key (after the accounts exist; T-10's procedure) | the three outcomes as expected |
| 4 | If the adapter must change: release an Action patch (owner approval) | released, or "no change needed" recorded |
| 5 | Pass the same result to FlagParity's side (O-7: its wrapper also sends no version) | the hand-over recorded |

When a new version becomes Current (immediately or after a delay) is not known (U-7); steps 1–4 have to be done before
it does.

### Q5. Also each quarter

- The pinned third-party Actions (`actions/setup-python` v7.1.0, `actions/cache` v6.1.0, by commit SHA): note new
  releases and security advisories. Changing a pin is an Action release (owner approval).
- Re-run `python3.12 -m unittest discover -s action/tests` on the current tree and record the count.

## Where records go

- **`DECISIONS.md`** (project root) is the source of truth for decisions. Append at the end a new top-level section
  `# BUSINESS — <WHAT> (<YYYY-MM-DD>)`, with an italic preamble saying where the work was done, what was not touched
  and that nothing was committed, pushed, created, posted or spent (or what was, with the owner's approval). Entries
  continue the numbering `BR-<n>` (build 7 ends at the number given in `BUSINESS-PHASE2-7.md`). An owner decision is
  written as "owner decision <date>"; when it overrides the design or an earlier entry, say which wording is
  superseded.
- **`BUSINESS-PHASE2-<n>.md`** (project root): one report per build session, `n` the next integer. A follow-up session
  on the same build adds a numbered addendum section to that build's report (as build 4 §7, build 5 §7) instead of a
  new file. Open questions are `J-<n>`, numbered on from the last report; preconditions are `P-<n>`.
- **Quarterly maintenance runs**: until the owner names a new phase, each run is recorded as the next
  `BUSINESS-PHASE2-<n>.md`, titled "quarterly maintenance <YYYY> Q<k>", with the step table of Q1–Q5, and summarised
  in `DECISIONS.md` as above. `SURFACES.md` carries the latest re-check date and result. A separate series for maintenance
  records may be chosen later (J-96).

## Before publication (preconditions)

Status at the first release, `v1.0.0` (2026-12-08). By owner decision of 2026-12-07 the Action was published without
waiting for a legal review; the rows still open below were open at publication and are disclosed in `README.md`.

| # | Precondition | From | Resolved by |
|---|---|---|---|
| P-1 | `wrapper/licence_config.py`: RepoGrant's own Polar `ORGANIZATION_ID` and `BENEFIT_ID` — **set by T-11 (2026-11-30)**. The product's checkout link is in the README's price paragraph since `v1.0.1` (2026-12-08) | J-37 | T-11 (identifiers); checkout link `v1.0.1` (2026-12-08) |
| P-2 | On GitHub's runners: the pinned setup-python and actions/cache behave as emulated here (`python-path`, `update-environment: false`, cache across jobs); three operating systems; forks; SARIF upload and display. **Three operating systems: measured in the free tier (BR-58 found the Windows encoding defect; BR-59 fixed it and measured ubuntu / windows / macos-latest, 33 trees, verdicts byte-identical to the public CLI but for the Windows path separator).** setup-python on all three; paid with the cache on Linux (BR-57). Still open: forks; SARIF upload and display; the paid tier on Windows and macOS; `mode: diff` and `mode: org` on Windows and macOS (listed in `README.md`, "How the Action runs") | J-46 | open at publication |
| P-3 | Whether the OASIS SARIF schema fixture (`tests/fixtures/sarif-schema-2.1.0.json`) may be distributed in a public repository. Since BR-52 OASIS's copyright notice and Notices go with it in `tests/fixtures/NOTICE-OASIS-SARIF.txt` (the fixture is byte-identical). Shipped this way in `v1.0.0` (owner decision: the notice file goes with the fixture at launch); `tests/test_launch.py` checks the notice and the fixture's hash | J-35 | done (2026-12-08) |
| P-4 | Diff SARIF `baselineState: absent` results: kept as built in `v1.0.0`; how code scanning shows them is not measured (disclosed in `README.md`). Dropping them or moving them to another file would be a later release | J-60 | open at publication; owner decision after measurement |
| — | The repository and display name: `NagaYu/repogrant-action`, `name: 'RepoGrant'` | R-17 | owner (2026-12-08) |
| — | The pre-publication markers in the four customer documents: resolved and removed, as owner-approved (owner decision 2026-12-07) | T-9 | done (2026-12-08); `tests/test_launch.py` |

## Before sales start (conditions)

Sales started on 2026-12-08 (`v1.0.1`), when all of these held:

1. **C1**: Polar approves the owner (as an individual in Japan); RepoGrant's own Polar organisation, benefit (licence
   keys, 12 months, no activation) and product exist (T-11). Done: identity, payout account and support e-mail
   checked; product "RepoGrant CI Licence (12 months)" created. Polar's account review: approved; checkout link
   created (both 2026-12-08). Support address: repogrant@icloud.com.
2. **C5**: the frozen surfaces (`SURFACES.md`) and the paid terms (`LICENSE-PAID-TERMS.md`) exist as drafts (done in
   build 7) **and the owner has made a legal judgement on them**, including L-1 to L-6. Owner decision 2026-12-07:
   published as version 1.0 without waiting for a lawyer's review; the documents say they are not legal advice.
3. T-10: the end-to-end test in Polar's sandbox (issue, validate, expire, revoke, 429). Measured for RepoGrant's
   scopes in BR-56 (cases a–d: valid, another organisation, another benefit, unknown key); expiry, revocation and the 429 lockout were
   measured on FlagParity's side against the same Polar endpoint, not again here.
4. P-1 to P-4 above, and the publication of the Action repository (owner approval). Published 2026-12-08.
5. The price is fixed: US$240 per GitHub account for 12 months, one-time, no automatic renewal (R-16).
