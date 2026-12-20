"""Entry point of the wrapper (the Action's own code; the detector is never imported here).

  <python> -E -s -X utf8 -m wrapper init         --work DIR
  <python> -E -s -X utf8 -m wrapper licence-prep --work DIR
  <python> -E -s -X utf8 -m wrapper licence      --work DIR
  <python> -E -s -X utf8 -m wrapper select       --work DIR --tier free|paid
  <python> -E -s -X utf8 -m wrapper detect       --work DIR
  <python> -E -s -X utf8 -m wrapper render       --work DIR --tier free|paid
  <python> -E -s -X utf8 -m wrapper cleanup      --work DIR

run from the action directory. `--tier` is the free / paid mode; it is an explicit argument of select and render
only. action.yml passes the licence step's `tier` output (build 3, J-1 resolved). There is no other way to set it:
no environment variable, no file. When DIR/licence.json exists (the licence step ran), select and render check that
`--tier` is its mode; if not, they record an internal error and run free (RG J-38). detect never gets the tier.

The licence key (RG_LICENCE_KEY) is in the environment of licence-prep and licence only. Their internal errors are
recorded with the exception type alone (never its message) and never with a traceback.

The Action's inputs come from RG_* environment variables set by action.yml (RG_NAME is `github.repository`);
GITHUB_WORKSPACE, GITHUB_OUTPUT, GITHUB_STEP_SUMMARY and RUNNER_TEMP are used as documented by GitHub.

`mode: diff` (paid, build 4): detect runs the detector once per tree (base, then head; same --name) into
DIR/report-base.json and DIR/report-head.json. A side whose run fails is recorded (internal error) and the other side
still runs; render makes the diff (wrapper/diff.py) from what exists; with neither, there is no diff.

`mode: org` (paid, build 5): detect runs the detector once per repository to judge (selection.json `trees`, input
order; --name = the entry as given) into DIR/org/<input index>.json, and writes DIR/org-detect.json when it has gone
through them all. A repository whose run fails is `failed` in org.json (`no-verdict`; its message goes to the step log
only); render records one internal error naming how many there are (RG A-1, so that `on-error: fail` applies).
render builds org.json (wrapper/org.py) and copies each verdict, byte for byte, to out-dir/reports/<n>.json. The gate
is the scan's `fail-on` / `fail-on-severity` over every judged repository: exit 1 when any one of them hits (RG BR-35)
or, with the gate applied, when a repository has no verdict (RG A-1); org.json holds neither the gate settings nor its
result (I-3). No annotations of findings, no SARIF or JUnit.

Exit codes: every step but render exits 0 (a usage error of the entry itself is 2). render exits with the Action's
code (wrapper/gate.py): 0 pass / free tier / internal error with `on-error: warn`; 1 paid and the gate is hit
(including a tree with no verdict although the detector was run on it, RG A-1), or free with `on-licence-loss: fail`
after the licence was lost; 2 paid and an input error, or an internal error with
`on-error: fail`. Internal errors of any step are recorded in DIR/errors.json and reported (and counted) by render.
cleanup runs with `if: always()`.

out-dir (RG A-3): it is normalised, and when it is inside the workspace (where the checked-out tree can place symbolic
links) no part of it below the workspace may be a symbolic link or junction, nor its `reports/` directory (org):
otherwise nothing is written or removed there and an internal error is recorded. Every file is written to a new
`<name>.tmp` (created exclusively, never through a link; an old one is removed first) and moved into place with
os.replace, which replaces a link at the destination instead of writing through it.

Step outputs (RG A-4): render collects them before it computes the exit code. A value with a line break cannot be a
step output (gh.set_output refuses it): it is left empty and recorded as an internal error before the code is
computed, so the summary's exit code is the step's.
"""
import json
import os
import shutil
import sys
import traceback

# The licence modules `licence` and `licence_config` (-> `polar`: socket, ssl, http.client) are imported inside the
# licence-prep and licence steps only, so that no other step's process loads a network module (RG J-85, BR-40).
from . import detect, diff, diff_render, gate, gh, junit, licence_state, org, org_render
from . import render, sarif, selection
from . import vendor_check
from . import workdir as W

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(HERE, "vendor")
PINNED_PYTHON = (3, 12)   # R-1
OUT_NAME = "report.json"  # J-13
OUT_FILES = (OUT_NAME, sarif.FILE_NAME, junit.FILE_NAME)
DIFF_REPORT_NAMES = {"base": "report-base.json", "head": "report-head.json"}   # keep-reports (RG J-58)
DIFF_OUT_FILES = (diff.FILE_NAME, sarif.FILE_NAME) + tuple(DIFF_REPORT_NAMES.values())
ORG_WORK_DIR = "org"            # DIR/org/<input index>.json: one verdict per judged repository (build 5)
ORG_DETECT = "org-detect.json"  # written by detect once every repository has been run


def _inputs(env):
    return {key: env.get("RG_" + name.upper().replace("-", "_"), "") for name, key in selection.INPUT_KEYS.items()}


def _workspace(env):
    ws = env.get("GITHUB_WORKSPACE")
    if not ws or not os.path.isdir(ws):
        raise RuntimeError("GITHUB_WORKSPACE is not set or not a directory")
    return os.path.abspath(ws)


def cmd_init(work, env, tier):
    problems = vendor_check.check(VENDOR)
    if problems:
        W.record_error(work, "init", "bundled files do not match vendor/MANIFEST.json (%d problem(s), first: %s); "
                       "the detector was not run" % (len(problems), problems[0]))
    if sys.version_info[:2] != PINNED_PYTHON:
        W.record_error(work, "python", "Python %d.%d is not the pinned %d.%d" % (sys.version_info[:2] + PINNED_PYTHON))


# ---- ① licence (build 3; T-4, T-5) ------------------------------------------------------------------------------
KEY_STEPS = ("licence-prep", "licence")
KEY_ENV = "RG_LICENCE_KEY"
LICENCE_CACHE_DIRNAME = "repogrant-licence-cache"   # = licence.CACHE_DIRNAME (tested); cleanup does not import licence


def cmd_licence_prep(work, env, tier):
    """The cache key (a hash only, §2.4), the restore prefix and the emptied cache directory; all '' without a key
    (the cache steps are skipped then)."""
    from . import licence, licence_config   # RG J-85: the licence steps only
    outs = licence.prepare(env.get(KEY_ENV, ""), env.get("RUNNER_TEMP") or "", licence.SystemClock(),
                           licence_config.PROVIDER, licence_config.provider_ref().get("organization_id"))
    for k in ("cache-key", "cache-restore-prefix", "cache-path"):
        gh.set_output(k, outs[k])


def cmd_licence(work, env, tier):
    """One verification per run at most (§2.1: whatever the mode, however many trees). Writes licence.json and the
    `tier` and `cache-save` outputs. FREE_NO_KEY is written first, so that a failure below never leaves the run
    without a state; a bug of ours with a key fails open (PAID_UNVERIFIED / action_side, as FlagParity's J-61)."""
    W.write_json(work, W.LICENCE, licence_state.free_no_key())
    from . import licence, licence_config   # RG J-85: the licence steps only
    save = False
    try:
        doc, save = licence.run(env.get(KEY_ENV, ""), env.get("RG_CACHE_PATH", ""), env.get("RG_CACHE_HIT", ""),
                                licence_config.adapter(), licence_config.provider_ref())
        W.write_json(work, W.LICENCE, licence_state.validate(doc))
    except Exception:
        save = False
        if licence.normalise_key(env.get(KEY_ENV, "")):
            W.write_json(work, W.LICENCE, licence_state.make("PAID_UNVERIFIED", unverified_cause="action_side"))
        raise
    finally:
        gh.set_output("tier", licence_state.mode(W.read_json(work, W.LICENCE)))
        gh.set_output("cache-save", "true" if save else "false")


def read_licence(work):
    """(licence-state document or None if the licence step did not run, problem or None)."""
    try:
        return licence_state.validate(W.read_json(work, W.LICENCE)), None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError):
        return None, "licence.json could not be read"


def effective_tier(work, step, tier):
    """RG J-38: `--tier` must be licence.json's mode when the licence step ran; otherwise free."""
    lic, problem = read_licence(work)
    if problem:
        W.record_error(work, step, problem + "; the run is free")
        return "free", None
    if lic is not None and licence_state.mode(lic) != tier:
        W.record_error(work, step, "the tier given (%s) is not the licence state's (%s); the run is free"
                       % (tier, lic["state"]))
        return "free", lic
    return tier, lic


def fork_head(env):
    """The head repository of a `pull_request` run from another repository (a fork), else None (design §2.4)."""
    head = (env.get("RG_PR_HEAD_REPO") or "").strip()
    if env.get("RG_EVENT_NAME") == "pull_request" and head and head != env.get("RG_NAME", ""):
        return head
    return None


def cmd_select(work, env, tier):
    tier, _lic = effective_tier(work, "select", tier)
    W.write_json(work, W.SELECTION, selection.select(tier, _workspace(env), _inputs(env), env.get("RG_NAME", "")))


def side_report(side):
    return "report-%s.json" % side


def org_report(work, index):
    return os.path.join(W.path(work, ORG_WORK_DIR), "%d.json" % index)


def cmd_detect(work, env, tier):
    if any(e["step"] == "init" for e in W.errors(work)):
        return
    sel = W.read_json(work, W.SELECTION)
    if sel.get("mode") == "org":
        os.makedirs(W.path(work, ORG_WORK_DIR), exist_ok=True)
        results = {}
        for t in sel.get("trees") or []:
            ok, msg = detect.run(VENDOR, t["tree"], t["name"], org_report(work, t["index"]), environ=env)
            results[str(t["index"])] = None if ok else msg
            if not ok:   # the step log only: org.json records the reason code (no paths, no stderr)
                sys.stdout.write("RepoGrant org: %s: no verdict (%s)\n" % (t["name"], msg))
        W.write_json(work, ORG_DETECT, results)
        return
    if sel.get("mode") == "diff":
        for t in sel.get("trees") or []:
            ok, msg = detect.run(VENDOR, t["tree"], sel["name"], W.path(work, side_report(t["side"])), environ=env)
            if not ok:
                W.record_error(work, "detect", "%s: %s" % (t["side"], msg))
        return
    if not sel.get("tree"):
        return
    ok, msg = detect.run(VENDOR, sel["tree"], sel["name"], W.path(work, W.REPORT), environ=env)
    if not ok:
        W.record_error(work, "detect", msg)


class OutDirLink(RuntimeError):
    """RG A-3: out-dir, or its reports/ directory, passes through a symbolic link inside the workspace."""


def _is_link(p):
    return os.path.islink(p) or bool(getattr(os.path, "isjunction", lambda _p: False)(p))


def _no_links_below(ws, d):
    """RG A-3: when d is inside the workspace, no existing part of it below the workspace may be a link (the checked-out
    tree can place one there and send the writes, or the removals of a run with no verdict, outside)."""
    if not ws:
        return
    ws = os.path.abspath(ws)
    nws, nd = os.path.normcase(ws), os.path.normcase(d)
    if nd != nws and not nd.startswith(nws.rstrip(os.sep) + os.sep):
        return
    p = ws
    for part in os.path.relpath(d, ws).split(os.sep):
        if part in ("", "."):
            continue
        p = os.path.join(p, part)
        if _is_link(p):
            raise OutDirLink("the paid outputs were not written: out-dir passes through a symbolic link in the "
                             "workspace (%s)" % os.path.relpath(p, ws))


def _out_dir(raw, ws, runner_temp):
    """The out-dir, normalised (so `..` is not resolved through a link), checked by _no_links_below (RG A-3)."""
    if not raw:
        if not runner_temp:
            raise RuntimeError("RUNNER_TEMP is not set")
        return os.path.join(runner_temp, "repogrant-out")
    d = os.path.abspath(raw if os.path.isabs(raw) else os.path.join(ws, raw))
    _no_links_below(ws, d)
    return d


def _subdir(d, name):
    """A directory inside out-dir (org's reports/): never a link (RG A-3)."""
    p = os.path.join(d, name)
    if _is_link(p):
        raise OutDirLink("the paid outputs were not written: %s in out-dir is a symbolic link" % name)
    return p


def _write_new(p, data):
    """RG A-3: bytes to p through a new p.tmp (exclusive create: never through a link), then os.replace (a link at p is
    replaced, not followed)."""
    tmp = p + ".tmp"
    if os.path.lexists(tmp):
        os.remove(tmp)
    with open(tmp, "xb") as fh:
        fh.write(data)
    os.replace(tmp, p)


def _put(d, name, text):
    p = os.path.join(d, name)
    _write_new(p, text.encode("utf-8"))
    return os.path.abspath(p)


def _copy(src, dest):
    """The detector's verdict bytes to dest, unchanged (I-1), as _write_new (RG A-3: shutil.copyfile followed a link
    at dest)."""
    with open(src, "rb") as fh:
        _write_new(dest, fh.read())


def _out_error(work, e):
    if isinstance(e, OutDirLink):
        W.record_error(work, "render", str(e))
    else:
        W.record_error(work, "render", "the paid outputs could not be written to out-dir (%s)" % type(e).__name__)


def checked_outputs(work, values):
    """RG A-4: the step outputs, in order, before the exit code is computed. A value with a line break cannot be a step
    output: it is left empty and recorded as an internal error now, so that the exit code accounts for it."""
    out = {}
    for k, v in values.items():
        v = str(v)
        if "\n" in v or "\r" in v:
            W.record_error(work, "render", "the step output `%s` holds a line break and is left empty" % k)
            v = ""
        out[k] = v
    return out


def set_outputs(values):
    for k, v in values.items():
        gh.set_output(k, v)


def write_paid(work, sel, report, env):
    """Writes report.json (bytes as the detector printed them, I-1), repogrant.sarif and junit.xml to out-dir.
    Returns the paths. With no verdict nothing is written and earlier runs' files are removed (an empty SARIF upload
    would close existing code-scanning alerts)."""
    outs = {"report-path": "", "sarif-path": "", "junit-path": ""}
    d = _out_dir(sel.get("out_dir") or "", env.get("GITHUB_WORKSPACE") or "", env.get("RUNNER_TEMP"))
    os.makedirs(d, exist_ok=True)
    if report is None:
        for n in OUT_FILES:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                os.remove(p)
        return outs
    dest = os.path.join(d, OUT_NAME)
    _copy(W.path(work, W.REPORT), dest)
    outs["report-path"] = os.path.abspath(dest)
    doc = sarif.build(report, sel.get("tree_rel") or "", sarif.tree_reader(sel.get("tree")))
    outs["sarif-path"] = _put(d, sarif.FILE_NAME, sarif.dumps(doc))
    outs["junit-path"] = _put(d, junit.FILE_NAME, junit.build(report, sel.get("gate")))
    return outs


def _remove(d, names):
    for n in names:
        p = os.path.join(d, n)
        if os.path.isfile(p):
            os.remove(p)


def write_diff(work, sel, doc, side_bytes, side_docs, env):
    """paid diff: diff.json, the head's SARIF (with baselineState; none when the head has no verdict) and, with
    keep-reports, the two verdicts (bytes as the detector printed them, I-1). With no diff nothing is written and
    earlier runs' files of these names are removed. Files that this run does not write are removed too."""
    outs = {"diff-path": "", "sarif-path": "", "report-path": "", "base-report-path": ""}
    d = _out_dir(sel.get("out_dir") or "", env.get("GITHUB_WORKSPACE") or "", env.get("RUNNER_TEMP"))
    os.makedirs(d, exist_ok=True)
    if doc is None:
        _remove(d, DIFF_OUT_FILES)
        return outs
    outs["diff-path"] = _put(d, diff.FILE_NAME, diff.dumps(doc))
    trees = {t["side"]: t for t in sel.get("trees") or []}
    head, base = side_docs.get("head"), side_docs.get("base")
    if head is not None:
        bt, ht = trees.get("base", {}), trees.get("head", {})
        sdoc = sarif.build_diff(head, ht.get("rel") or "", sarif.tree_reader(ht.get("tree")),
                                base, bt.get("rel") or "", sarif.tree_reader(bt.get("tree")))
        outs["sarif-path"] = _put(d, sarif.FILE_NAME, sarif.dumps(sdoc))
    else:
        _remove(d, (sarif.FILE_NAME,))
    for side, name in DIFF_REPORT_NAMES.items():
        key = "report-path" if side == "head" else "base-report-path"
        if sel.get("keep_reports") and side_bytes.get(side) is not None:
            dest = os.path.join(d, name)
            _copy(W.path(work, side_report(side)), dest)
            outs[key] = os.path.abspath(dest)
        else:
            _remove(d, (name,))
    return outs


def _read_side(work, side):
    """(bytes, verdict) of one side, or (None, None) with an internal error recorded if it is not a verdict."""
    p = W.path(work, side_report(side))
    if not os.path.isfile(p):
        return None, None
    with open(p, "rb") as fh:
        data = fh.read()
    try:
        doc = json.loads(data.decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("report_version") != "1.0":
            raise ValueError("unexpected verdict")
    except ValueError:
        W.record_error(work, "render", "the %s verdict is not a report_version 1.0 JSON document" % side)
        return None, None
    return data, doc


def render_diff(work, env, sel, lic):
    """paid `mode: diff`. Returns the exit code."""
    side_bytes, side_docs = {}, {}
    for t in sel.get("trees") or []:
        side_bytes[t["side"]], side_docs[t["side"]] = _read_side(work, t["side"])
    doc = None
    if side_bytes.get("base") is not None or side_bytes.get("head") is not None:
        doc = diff.build(side_bytes.get("base"), side_bytes.get("head"))
    try:
        outs = write_diff(work, sel, doc, side_bytes, side_docs, env)
    except (OSError, RuntimeError, ValueError) as e:
        _out_error(work, e)
        outs = {}
    # a side with no verdict counts alike for base and head, and with neither (no diff document) too (RG BR-26)
    no_verdict = [t["side"] for t in sel.get("trees") or [] if side_bytes.get(t["side"]) is None]
    hits = gate.diff_hits(doc, sel.get("gate"), no_verdict)
    values = {}
    if lic is not None:
        values["licence-state"] = lic["state"]
    for k in ("report-path", "sarif-path", "diff-path"):
        values[k] = outs.get(k, "")
    values["junit-path"] = ""
    head = side_docs.get("head")
    values["finding-count"] = "" if head is None else str(head["summary"]["total_findings"])
    values["escalation-count"] = "" if doc is None else str(doc["summary"]["escalation_count"])
    values["gate"] = gate.gate_output(doc, sel, hits["total"])
    values = checked_outputs(work, values)   # RG A-4: before the exit code
    errors = W.errors(work)
    code = gate.exit_code("paid", sel, errors, hits["total"], lic["state"] if lic else None)
    diff_render.emit(doc, sel, errors, outs, hits, code, lic=lic)
    set_outputs(values)
    return code


def write_org(work, sel, doc, blobs, env):
    """paid org: org.json and reports/<n>.json (each the detector's stdout bytes, I-1). Numbered reports that this
    run does not write are removed (no stale verdict of an earlier run is left beside org.json); with no org document
    org.json is removed too. Other files in out-dir and in reports/ are not touched."""
    outs = {"org-path": ""}
    d = _out_dir(sel.get("out_dir") or "", env.get("GITHUB_WORKSPACE") or "", env.get("RUNNER_TEMP"))
    os.makedirs(d, exist_ok=True)
    rd = _subdir(d, org.REPORTS_DIR)
    n_written = 0
    if doc is None:
        _remove(d, (org.FILE_NAME,))
    else:
        os.makedirs(rd, exist_ok=True)
        for n, data in enumerate(blobs):
            _write_new(os.path.join(rd, "%d.json" % n), data)
        n_written = len(blobs)
    if os.path.isdir(rd):
        for name in os.listdir(rd):
            m = org.REPORT_NAME.match(name)
            if m and int(m.group(1)) >= n_written and os.path.isfile(os.path.join(rd, name)):
                os.remove(os.path.join(rd, name))
    if doc is not None:
        outs["org-path"] = _put(d, org.FILE_NAME, org.dumps(doc))
    return outs


def render_org(work, env, sel, lic):
    """paid `mode: org`. Returns the exit code: 2 for an input error / internal error with `on-error: fail`, else 1
    when at least one judged repository hits the gate (RG BR-35) or, with the gate applied, a repository has no verdict
    although the detector was run on it (RG A-1), else 0."""
    doc, blobs = None, []
    not_scanned = 0   # RG A-1: detect did not finish although the detector was to run (no `init` error)
    if not sel.get("input_errors"):
        try:
            W.read_json(work, ORG_DETECT)
            detected = True
        except (OSError, ValueError):
            detected = False
        if detected:
            verdicts = {}
            for t in sel.get("trees") or []:
                p = org_report(work, t["index"])
                if os.path.isfile(p):
                    with open(p, "rb") as fh:
                        verdicts[t["index"]] = fh.read()
                else:
                    verdicts[t["index"]] = None
            doc, blobs = org.build(sel.get("org_input") or {}, sel.get("entries") or [], verdicts)
        else:
            if not W.errors(work):
                W.record_error(work, "render", "the repositories were not scanned (the detect step did not finish)")
            if not any(e.get("step") == "init" for e in W.errors(work)):
                not_scanned = len(sel.get("trees") or [])
    try:
        outs = write_org(work, sel, doc, blobs, env)
    except (OSError, RuntimeError, ValueError) as e:
        _out_error(work, e)
        outs = {}
    hit_repos = [] if doc is None else gate.org_hits(doc["repos"], [json.loads(b.decode("utf-8")) for b in blobs],
                                                     sel.get("gate"))
    # RG A-1: a repository with no verdict counts against the gate whenever it is applied, and is an internal error
    no_verdict = [] if doc is None else [f for f in doc["failed"] if f["reason"] == "no-verdict"]
    if no_verdict:
        W.record_error(work, "render", "%d repositor%s gave no verdict (listed under Failed, reason `no-verdict`)"
                       % (len(no_verdict), "y" if len(no_verdict) == 1 else "ies"))
    counted = (len(no_verdict) + not_scanned) if gate.counts_analysis_failure(sel.get("gate")) else 0
    n = len(hit_repos) + counted
    values = {}
    if lic is not None:
        values["licence-state"] = lic["state"]
    values["org-path"] = outs.get("org-path", "")
    for k in ("report-path", "sarif-path", "junit-path"):
        values[k] = ""
    values["repo-count"] = "" if doc is None else str(doc["counts"]["judged"])
    values["finding-count"] = "" if doc is None else str(doc["totals"]["total_findings"])
    values["gate"] = gate.gate_output(doc, sel, n)
    values = checked_outputs(work, values)   # RG A-4: before the exit code
    errors = W.errors(work)
    code = gate.exit_code("paid", sel, errors, n, lic["state"] if lic else None)
    org_render.emit(doc, sel, errors, outs, code, lic=lic, hit_repos=hit_repos,
                    no_verdict=no_verdict if counted else (), not_scanned=not_scanned if counted else 0)
    set_outputs(values)
    return code


def cmd_render(work, env, tier):
    rpath = W.path(work, W.REPORT)
    tier, lic = effective_tier(work, "render", tier)
    try:
        try:
            sel = W.read_json(work, W.SELECTION)
        except (OSError, ValueError):
            sel = {"warnings": [], "input_errors": [], "name": env.get("RG_NAME", ""), "tree_rel": None,
                   "gate": None, "on_error": gate.DEFAULT_ON_ERROR,
                   "on_licence_loss": selection.DEFAULT_ON_LICENCE_LOSS}
        if sel.get("mode") in ("diff", "org"):
            if tier == "paid":
                return (render_diff if sel["mode"] == "diff" else render_org)(work, env, sel, lic)
            # the selection was made for the paid tier, but the tier is free now (J-38): nothing is reported
            W.record_error(work, "render", "the selection is for `mode: %s` (paid) but the tier is free; the run "
                           "is free and reports no verdict" % sel["mode"])
            sel = dict(sel, trees=[], tree_rel=None)
        report, outs = None, {}
        if os.path.isfile(rpath):
            try:
                report = W.read_json(work, W.REPORT)
                if not isinstance(report, dict) or report.get("report_version") != "1.0":
                    raise ValueError("unexpected verdict")
            except ValueError:
                W.record_error(work, "render", "the verdict is not a report_version 1.0 JSON document")
                report = None
        if tier == "paid":
            try:
                outs = write_paid(work, sel, report, env)
            except (OSError, RuntimeError, ValueError) as e:
                _out_error(work, e)
                outs = {"report-path": "", "sarif-path": "", "junit-path": ""}
        n_hits = len(gate.hits(report, sel.get("gate"))) if (tier == "paid" and report is not None) else 0
        # RG A-1: no verdict although the detector was to run on the tree (no input error, no `init` error) is an
        # analysis failure, and counts against the gate whenever it is applied
        failed = (tier == "paid" and report is None and bool(sel.get("tree")) and not sel.get("input_errors")
                  and not any(e.get("step") == "init" for e in W.errors(work))
                  and gate.counts_analysis_failure(sel.get("gate")))
        values = {}
        if lic is not None:
            values["licence-state"] = lic["state"]
        if tier == "paid":
            for k in ("report-path", "sarif-path", "junit-path"):
                values[k] = outs.get(k, "")
            values["finding-count"] = "" if report is None else str(report["summary"]["total_findings"])
            values["gate"] = gate.gate_output(report, sel, n_hits)
        values = checked_outputs(work, values)   # RG A-4: before the exit code
        errors = W.errors(work)
        code = gate.exit_code(tier, sel, errors, n_hits + (1 if failed else 0), lic["state"] if lic else None)
        render.emit(report, sel, tier, errors, outs, n_hits=n_hits, code=code, lic=lic, fork=fork_head(env),
                    analysis_failure=failed)
        set_outputs(values)
        return code
    finally:
        if tier == "free":
            for p in (rpath, W.path(work, side_report("base")), W.path(work, side_report("head"))):
                if os.path.exists(p):
                    os.remove(p)  # R-5: no machine-readable output in the free tier
            shutil.rmtree(W.path(work, ORG_WORK_DIR), ignore_errors=True)


def _on_error(work):
    try:
        return W.read_json(work, W.SELECTION).get("on_error") or gate.DEFAULT_ON_ERROR
    except (OSError, ValueError, AttributeError):
        return gate.DEFAULT_ON_ERROR


def cmd_cleanup(work, env, tier):
    """The work directory, and the licence cache directory (after the save step; it only ever holds the record;
    removed only when it is the path licence-prep makes)."""
    shutil.rmtree(work, ignore_errors=True)
    cache_dir, rt = env.get("RG_CACHE_PATH", ""), env.get("RUNNER_TEMP", "")
    if cache_dir and rt and os.path.abspath(cache_dir) == os.path.join(os.path.abspath(rt), LICENCE_CACHE_DIRNAME):
        shutil.rmtree(cache_dir, ignore_errors=True)


COMMANDS = {"init": cmd_init, "licence-prep": cmd_licence_prep, "licence": cmd_licence, "select": cmd_select,
            "detect": cmd_detect, "render": cmd_render, "cleanup": cmd_cleanup}
TIERED = ("select", "render")


def parse(argv):
    """(command, work, tier) or None."""
    if len(argv) < 3 or argv[0] not in COMMANDS or argv[1] != "--work" or not argv[2]:
        return None
    name, work, rest = argv[0], argv[2], argv[3:]
    if name in TIERED:
        if len(rest) != 2 or rest[0] != "--tier" or rest[1] not in selection.TIERS:
            return None
        return name, work, rest[1]
    return (name, work, None) if not rest else None


def main(argv):
    parsed = parse(argv)
    if parsed is None:
        sys.stderr.write(__doc__)
        return 2
    name, work, tier = parsed
    env = dict(os.environ)
    try:
        rc = COMMANDS[name](work, env, tier)
        return rc if isinstance(rc, int) else 0
    except Exception as e:  # noqa: BLE001 - reported; fails the job only with paid `on-error: fail` (render)
        # the key steps: the exception's type only (its message or a traceback could carry the key)
        msg = type(e).__name__ if name in KEY_STEPS else "%s: %s" % (type(e).__name__, str(e)[:200])
        try:
            W.record_error(work, name, msg)
        except OSError:
            pass
        gh.warning("RepoGrant internal error in %s: %s" % (name, msg), title="RepoGrant")
        if env.get("REPOGRANT_DEBUG") == "1" and name not in KEY_STEPS:
            traceback.print_exc()
    if name == "render" and tier == "paid" and _on_error(work) == "fail":
        return 2
    return 0


if __name__ == "__main__":
    # The wrapper's own stdout (workflow commands, annotations, log lines): LF on every runner (BR-59; with -X utf8
    # from action.yml it is also UTF-8). Not done in main(): the tests call main() with stdout redirected.
    sys.stdout.reconfigure(newline="\n")
    sys.exit(main(sys.argv[1:]))
