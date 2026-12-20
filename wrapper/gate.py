"""The single-scan gate and the exit code (BUSINESS-PHASE1-DESIGN.md §3.2, §3.3, §4.6 (scan row), R-7; T-3).

Inputs (paid only; the free tier ignores them and always exits 0):
  fail-on            none (design default) | any | a list of classes such as `R3,R4,R5` (comma or space separated,
                     case-insensitive). `any` is the `--strict` equivalent and is not a paid differentiator (§3.3).
  fail-on-severity   high | medium | info. Narrows the hits of a class list; empty = the design default `medium`.
                     For `any` it narrows only when it is given: an empty value keeps `any` equal to `--strict`
                     (every finding counts), as the design states (J-24).
  on-error           warn (design default) | fail.

Exit codes (§4.6, the build-2 table, BUSINESS-PHASE2-2.md §2; the last row is build 3's):
  0  pass / free tier / internal error with `on-error: warn`
  1  paid: at least one finding hits the gate, or the tree has no verdict although the detector was run on it
     (an analysis failure; counted whenever `fail-on` is not `none`: RG A-1, owner approval 2026-12-20)
  2  paid: input error (nothing was checked), or an internal error with `on-error: fail`
  1  free: `on-licence-loss: fail` and the licence was lost (FREE_INVALID or FREE_EXPIRED; §2.6). FREE_NO_KEY is
     not a loss (no key, or a pull request from a fork).

The diff gate (`mode: diff`, design §4.6 diff rows, R-7; build 4, T-6):
  fail-on                     escalation (default) | new-findings | escalation,new-findings | none
  fail-on-judgeability-loss   true (default) | false. With `escalation`, also count the judgeability-lost cells and the
                              parse problems the head adds. With any `fail-on` value but `none` (since RG A-1, owner
                              approval 2026-12-20; before, with `escalation` only), also count an analysis failure: a
                              side (base or head, or both) whose detector run gave no verdict, so the trees were not
                              compared. Base and head failures count alike (RG BR-26: J-56 changed by the owner,
                              2026-11-28).
  fail-on-severity            narrows `new-findings` (findings added); empty = medium.
The scan values (`any`, class lists) are input errors in `mode: diff`, and the diff values are input errors in scan.

The org gate (paid `mode: org`, design §5.2; RG BR-35, owner decision 2026-11-29): the scan's `fail-on` and
`fail-on-severity`, with the same words and meaning, applied to each judged repository's verdict. Exit 1 when at least
one judged repository has a finding that hits, or (RG A-1, owner approval 2026-12-20) at least one repository to
judge has no verdict although the detector was run on it (failed, reason `no-verdict`). The other failed entries,
duplicates and over-the-limit entries are not counted. `fail-on-judgeability-loss` is diff only (ignored with a
warning).

The analysis-failure rule (RG A-1): the content of the judged tree can make the detector give no verdict (the
detector's own defect behind A-1, ACTION-AUDIT.md). Before A-1 that switched the gate off: scan with `on-error: warn`
exited 0, org passed with nothing judged, diff passed with `fail-on: new-findings`. A tree that the gate was to judge
and that has no verdict now counts against the gate whenever the gate is applied. A failure on the Action's side before
the detector runs (the bundled files do not match: step `init`) is not an analysis failure; it stays an internal error
under `on-error`.

Pure functions of the verdict (or the diff document, or the org's verdicts) and the settings (I-3).
"""
import re

CLASSES = ("R1", "R2", "R3", "R4", "R5", "R6")
SEVERITIES = ("high", "medium", "info")          # the detector's finding severities, highest first
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}
DEFAULT_FAIL_ON = "none"                          # R-7
DEFAULT_FAIL_ON_SEVERITY = "medium"               # §4.6
DEFAULT_ON_ERROR = "warn"                         # R-7
DIFF_FAIL_ON = ("escalation", "new-findings")
DEFAULT_DIFF_FAIL_ON = ["escalation"]             # R-7
DEFAULT_JUDGEABILITY_LOSS = True                  # R-7
ON_ERROR = ("warn", "fail")
NOT_COUNTED_STEPS = ("python",)                   # a non-3.12 interpreter is a warning only (J-15)
LOST_STATES = ("FREE_INVALID", "FREE_EXPIRED")    # §2.6: the licence was lost (FlagParity's LOST_STATES)


def parse_fail_on(raw):
    """("none" | "any" | [classes in R1..R6 order], error or None)."""
    toks = [t for t in re.split(r"[\s,]+", (raw or "").strip()) if t]
    if not toks:
        return DEFAULT_FAIL_ON, None
    up = [t.upper() for t in toks]
    if up in (["NONE"], ["ANY"]):
        return up[0].lower(), None
    bad = [t for t, u in zip(toks, up) if u not in CLASSES]
    if bad:
        return None, ("`fail-on` %r is not `none`, `any` or a list of classes R1-R6 (`none` and `any` stand alone; "
                      "not recognised: %s)" % (raw, ", ".join(repr(b) for b in bad)))
    return [c for c in CLASSES if c in up], None


def parse_severity(raw):
    """(severity, given, error or None)."""
    s = (raw or "").strip().lower()
    if not s:
        return DEFAULT_FAIL_ON_SEVERITY, False, None
    if s not in SEVERITIES:
        return None, True, "`fail-on-severity` %r is not one of high, medium, info" % raw
    return s, True, None


def parse_on_error(raw):
    s = (raw or "").strip().lower()
    if not s:
        return DEFAULT_ON_ERROR, None
    if s not in ON_ERROR:
        return None, "`on-error` %r is not one of warn, fail" % raw
    return s, None


def settings(fail_on_raw, severity_raw):
    """(settings dict, [errors])."""
    fo, e1 = parse_fail_on(fail_on_raw)
    sev, given, e2 = parse_severity(severity_raw)
    errs = [e for e in (e1, e2) if e]
    if errs:
        return None, errs
    return {"fail_on": fo, "fail_on_severity": sev, "severity_given": given}, []


def describe(s):
    if s is None:
        return "not applied"
    fo = s["fail_on"]
    if fo == "none":
        return "`fail-on: none` (report only)"
    what = "any finding" if fo == "any" else "findings of %s" % ", ".join(fo)
    if fo == "any" and not s["severity_given"]:
        return "`fail-on: any`: %s, every severity (as `--strict`)" % what
    return "`fail-on: %s`: %s of severity %s or higher" % (fo if fo == "any" else ",".join(fo), what,
                                                           s["fail_on_severity"])


def is_hit(f, s):
    """Does finding f hit the gate settings s (None = gate not applied)?"""
    if s is None or s["fail_on"] == "none":
        return False
    if s["fail_on"] != "any" and f.get("check") not in s["fail_on"]:
        return False
    if s["fail_on"] == "any" and not s["severity_given"]:
        return True
    return SEVERITY_RANK.get(f.get("severity"), len(SEVERITIES)) <= SEVERITY_RANK[s["fail_on_severity"]]


def hits(report, s):
    """Indices into report["findings"] that hit the gate, in verdict order."""
    return [i for i, f in enumerate((report or {}).get("findings") or []) if is_hit(f, s)]


def org_hits(repos, verdicts, s):
    """The org gate: [{"row", "name", "hits", "findings"}] for each judged repository with at least one finding that
    hits s, in repos[] order (org.json's: total findings descending, then name). repos: org.json's `repos`;
    verdicts: the parsed verdicts in the same order (reports/<n>.json). Exit 1 iff the list is not empty."""
    out = []
    for n, (r, v) in enumerate(zip(repos or [], verdicts or [])):
        k = len(hits(v, s))
        if k:
            out.append({"row": n, "name": r["name"], "hits": k, "findings": len((v or {}).get("findings") or [])})
    return out


def counted_errors(errors):
    return [e for e in errors or [] if e.get("step") not in NOT_COUNTED_STEPS]


def exit_code(tier, sel, errors, n_hits, licence_state=None):
    """licence_state: the state in licence.json, or None when no licence step ran (the entry called directly)."""
    if tier != "paid":
        return 1 if (sel.get("on_licence_loss") == "fail" and licence_state in LOST_STATES) else 0
    if sel.get("input_errors"):
        return 2
    if counted_errors(errors) and sel.get("on_error") == "fail":
        return 2
    return 1 if n_hits else 0


def counts_analysis_failure(s):
    """RG A-1: does a tree with no verdict (the detector was run on it) count against the scan / org settings s?
    Whenever the gate is applied: s is not None and `fail-on` is not `none`."""
    return s is not None and s.get("fail_on") != "none"


def gate_output(report, sel, n_hits):
    """Step output `gate`: pass | fail | error (no verdict to gate) | off (the gate was not applied, J-25)."""
    if report is None:
        return "error"
    if sel.get("gate") is None:
        return "off"
    return "fail" if n_hits else "pass"


# ---- the diff gate (build 4, T-6) --------------------------------------------------------------------------------
def parse_diff_fail_on(raw):
    """("none" | [values in DIFF_FAIL_ON order], error or None)."""
    toks = [t for t in re.split(r"[\s,]+", (raw or "").strip()) if t]
    if not toks:
        return list(DEFAULT_DIFF_FAIL_ON), None
    low = [t.lower() for t in toks]
    if low == ["none"]:
        return "none", None
    bad = [t for t, u in zip(toks, low) if u not in DIFF_FAIL_ON]
    if bad:
        return None, ("`fail-on` %r is not valid with `mode: diff`: use escalation, new-findings (one or both) or none "
                      "(not recognised: %s)" % (raw, ", ".join(repr(b) for b in bad)))
    return [v for v in DIFF_FAIL_ON if v in low], None


def parse_bool(raw, name, default):
    s = (raw or "").strip().lower()
    if not s:
        return default, None
    if s not in ("true", "false"):
        return None, "`%s` %r is not one of true, false" % (name, raw)
    return s == "true", None


def diff_settings(fail_on_raw, severity_raw, judgeability_raw):
    """(settings dict, [errors]). The dict has kind "diff"; the scan settings have no kind."""
    fo, e1 = parse_diff_fail_on(fail_on_raw)
    sev, given, e2 = parse_severity(severity_raw)
    jl, e3 = parse_bool(judgeability_raw, "fail-on-judgeability-loss", DEFAULT_JUDGEABILITY_LOSS)
    errs = [e for e in (e1, e2, e3) if e]
    if errs:
        return None, errs
    return {"kind": "diff", "fail_on": fo, "fail_on_severity": sev, "severity_given": given,
            "judgeability_loss": jl}, []


def describe_diff(s):
    if s["fail_on"] == "none":
        return "`fail-on: none` (report only)"
    parts = []
    if "escalation" in s["fail_on"]:
        parts.append("escalations" + (" and judgeability losses (judgeability-lost cells, parse problems added, a side "
                                      "with no verdict)" if s["judgeability_loss"] else ""))
    if "new-findings" in s["fail_on"]:
        parts.append("findings added of severity %s or higher" % s["fail_on_severity"])
        if s["judgeability_loss"] and "escalation" not in s["fail_on"]:
            parts.append("a side with no verdict")   # RG A-1
    return "`fail-on: %s`: %s" % (",".join(s["fail_on"]), "; ".join(parts))


def new_finding_hit(f, s):
    return SEVERITY_RANK.get(f.get("severity"), len(SEVERITIES)) <= SEVERITY_RANK[s["fail_on_severity"]]


def failed_sides(doc, no_verdict=()):
    """The sides with no verdict, in ("base", "head") order: from the diff document, or, when there is none (no verdict
    on either side), from no_verdict (the sides the caller found without a verdict)."""
    if doc is not None:
        return tuple(k for k in ("base", "head") if (doc.get("analysis_failed") or {}).get(k))
    return tuple(k for k in ("base", "head") if k in (no_verdict or ()))


def diff_hits(doc, s, no_verdict=()):
    """{"escalation", "judgeability_lost", "parse_problems_added", "analysis_failure", "new_findings", "total"}:
    what counts towards exit code 1 under the settings s (None = gate not applied -> all 0). doc is None when neither
    side has a verdict; no_verdict then names the sides (both), and that failure counts like a one-sided one.
    analysis_failure is 1 when any side has no verdict (base, head or both alike: RG BR-26), with any `fail-on` value
    but `none` while `fail-on-judgeability-loss` is true (RG A-1; before, with `escalation` only)."""
    out = {"escalation": 0, "judgeability_lost": 0, "parse_problems_added": 0, "analysis_failure": 0,
           "new_findings": 0}
    if s is not None and s["fail_on"] != "none":
        sm = (doc or {}).get("summary")
        if "escalation" in s["fail_on"]:
            if sm is not None:
                out["escalation"] = sm["escalation_count"]
            if s["judgeability_loss"] and sm is not None:
                out["judgeability_lost"] = sm["judgeability_lost_count"]
                out["parse_problems_added"] = sm["parse_problems_added"]
        if s["judgeability_loss"]:   # RG A-1: every fail-on value, not only escalation
            out["analysis_failure"] = 1 if failed_sides(doc, no_verdict) else 0
        if "new-findings" in s["fail_on"] and doc is not None:
            out["new_findings"] = sum(1 for f in doc["findings"]["added"] if new_finding_hit(f, s))
    out["total"] = sum(out.values())
    return out


def escalation_is_gated(s):
    return s is not None and s["fail_on"] != "none" and "escalation" in s["fail_on"]
