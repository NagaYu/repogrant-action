"""Step ② select (BUSINESS-PHASE1-DESIGN.md §1.1 ②, §3.2, §4.2, §5.1; scan, paid diff from build 4, paid org from
build 5).

Decides the one input tree of this run, the gate settings, and what render reports about the inputs. Pure function
of the tier (an argument of the entry: the licence step's output, build 3), the workspace path and the Action's
inputs; no clock, no network, no licence key (the key reaches the licence steps only).

Behaviour (BUSINESS-PHASE2-1.md §4, BUSINESS-PHASE2-2.md §4):
  * mode '' or 'scan': the tree is `path` (relative to the workspace, or absolute inside it) or the workspace.
  * mode 'diff' / 'org': free -> runs as scan with a warning (§3.2).
  * paid mode 'diff' (build 4, T-6; §4.2, R-10): the two trees are `base-path` and `head-path`, sibling checkouts given
    relative to the workspace. Each must resolve (real path) to a directory inside the workspace with a `.git`
    DIRECTORY at its root (the detector's own test, os.path.isdir). A `.git` file (git worktree, submodule), no `.git`,
    an absolute path, a path outside the workspace, or two trees of which one contains the other (or both are the
    same) is an input error: nothing is checked, exit 2 (RG J-55). `path` is ignored with a warning. The gate is the
    diff gate (wrapper/gate.py: fail-on escalation | new-findings | none, fail-on-judgeability-loss,
    fail-on-severity). `keep-reports` (true | false, default false) writes the two verdicts to out-dir.
  * paid mode 'org' (build 5, T-7; §5.1 cases A and B, R-11): the repositories are the lines of `repos` and then
    those of `repos-file` (RG J-69), classified by wrapper/org.py (failed / duplicate / skipped_over_limit entries are
    recorded, the others judged, at most `max-repos`). No valid entry at all, an unreadable `repos-file`, an invalid
    `max-repos` or two nested repositories are input errors (exit 2). The gate is the single scan's (design §5.2;
    RG BR-35, owner decision 2026-11-29): `fail-on` and `fail-on-severity` with the same words and meaning as in
    scan (an invalid value is an input error), applied to each judged repository's verdict; one repository that hits
    is enough for exit 1. `fail-on-judgeability-loss` is ignored with a warning (diff only); `on-error` applies.
    `path`, `base-path`, `head-path` and `keep-reports` are ignored with a warning.
  * any other mode: free -> warning and scan; paid -> input error, nothing is checked, exit 2 (J-4).
  * a `path` that is not a directory inside the workspace: nothing is checked (free: warning; paid: input
    error, exit 2) (J-5).
  * paid: `fail-on`, `fail-on-severity` and `on-error` are parsed with the design defaults for empty values
    (none, medium, warn; J-6); an invalid value is an input error (nothing is checked, exit 2).
  * inputs that this tier ignores, or that this build does not implement yet, are listed as warnings (J-6).
  * `on-licence-loss` (build 3): free (design default) | fail, in both tiers, because it matters exactly when a
    licence was lost and the run is free (§2.6, R-7). An invalid value is a warning in the free tier (the default is
    used) and an input error in the paid tier, like every other paid input (RG J-40).
"""
import os

from . import gate, org

TIERS = ("free", "paid")
MODES = ("scan", "diff", "org")

# input name (as in action.yml) -> key in the inputs dict
INPUT_KEYS = {
    "mode": "mode", "path": "path", "base-path": "base_path", "head-path": "head_path", "repos": "repos",
    "repos-file": "repos_file", "max-repos": "max_repos", "fail-on": "fail_on", "fail-on-severity": "fail_on_severity",
    "fail-on-judgeability-loss": "fail_on_judgeability_loss", "out-dir": "out_dir",
    "on-licence-loss": "on_licence_loss", "on-error": "on_error", "keep-reports": "keep_reports",
}
DIFF_INPUTS = ("base-path", "head-path")
ORG_INPUTS = ("repos", "repos-file", "max-repos")
GATE_INPUTS = ("fail-on", "fail-on-severity", "fail-on-judgeability-loss", "on-error")
SIDES = ("base", "head")
ON_LICENCE_LOSS = ("free", "fail")
DEFAULT_ON_LICENCE_LOSS = "free"                  # R-7


def parse_on_licence_loss(raw):
    s = (raw or "").strip().lower()
    if not s:
        return DEFAULT_ON_LICENCE_LOSS, None
    if s not in ON_LICENCE_LOSS:
        return None, "`on-licence-loss` %r is not one of free, fail" % raw
    return s, None


def _given(inputs, name):
    return bool((inputs.get(INPUT_KEYS[name]) or "").strip())


def _inside(child, parent):
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def resolve_tree(ws, raw):
    """(absolute real path of the tree, its path relative to the workspace in '/' form ('' = the workspace), problem
    or None). The real path is what the detector gets; it must be a directory inside the workspace's real path."""
    ws_real = os.path.realpath(ws)
    raw = (raw or "").strip()
    if not raw:
        return ws_real, "", None
    cand = raw if os.path.isabs(raw) else os.path.join(ws, raw)
    real = os.path.realpath(cand)
    if not _inside(real, ws_real):
        return None, None, "`path` %r is outside the workspace" % raw
    if not os.path.isdir(real):
        return None, None, "`path` %r is not a directory" % raw
    rel = os.path.relpath(real, ws_real).replace(os.sep, "/")
    return real, ("" if rel == "." else rel), None


def resolve_checkout(ws, raw, input_name):
    """paid diff (§4.2, RG J-55): (real path, path relative to the workspace in '/' form, problem or None)."""
    raw = (raw or "").strip()
    if not raw:
        return None, None, "`%s` is required with `mode: diff`" % input_name
    if os.path.isabs(raw):
        return None, None, "`%s` %r must be relative to the workspace" % (input_name, raw)
    ws_real = os.path.realpath(ws)
    real = os.path.realpath(os.path.join(ws, raw))
    if not _inside(real, ws_real):
        return None, None, "`%s` %r is outside the workspace" % (input_name, raw)
    if not os.path.isdir(real):
        return None, None, "`%s` %r is not a directory" % (input_name, raw)
    rel = os.path.relpath(real, ws_real).replace(os.sep, "/")
    rel = "" if rel == "." else rel
    dotgit = os.path.join(real, ".git")
    if not os.path.isdir(dotgit):
        if os.path.lexists(dotgit):
            return None, None, ("`%s` %r has a `.git` that is not a directory (a git worktree or a submodule "
                                "checkout); check out base and head as two separate clones" % (input_name, raw))
        return None, None, "`%s` %r has no `.git` directory at its root" % (input_name, raw)
    return real, rel, None


def select_diff_trees(ws, inputs):
    """([{"side", "tree", "rel"}] for base and head, [problems])."""
    trees, problems = [], []
    for side in SIDES:
        real, rel, problem = resolve_checkout(ws, inputs.get(side + "_path"), side + "-path")
        if problem:
            problems.append(problem)
        else:
            trees.append({"side": side, "tree": real, "rel": rel})
    if len(trees) == 2:
        b, h = trees[0]["tree"], trees[1]["tree"]
        if b == h:
            problems.append("`base-path` and `head-path` are the same directory")
        elif _inside(b, h) or _inside(h, b):
            outer, inner = ("head-path", "base-path") if _inside(b, h) else ("base-path", "head-path")
            problems.append("`%s` is inside `%s`: base and head must be sibling checkouts, neither inside the other"
                            % (inner, outer))
    return (trees if not problems else []), problems


def parse_keep_reports(raw):
    return gate.parse_bool(raw, "keep-reports", False)


def select(tier, ws, inputs, name):
    if tier not in TIERS:
        raise ValueError("tier must be one of %s" % (TIERS,))
    if not name:
        raise ValueError("no --name for the detector (the action passes github.repository)")
    warnings, input_errors = [], []

    mode_raw = (inputs.get("mode") or "").strip()
    mode_req = mode_raw.lower() or "scan"
    if mode_req not in MODES:
        msg = "`mode` %r is not one of scan, diff, org" % mode_raw
        if tier == "paid":
            input_errors.append(msg + "; nothing was checked")
        else:
            warnings.append(msg + "; the free tier ran `scan`")
    elif mode_req != "scan":
        if tier == "free":
            warnings.append("`mode: %s` needs a paid licence; the free tier ran `scan` of the working tree" % mode_req)
    diff = tier == "paid" and mode_req == "diff"
    org_mode = tier == "paid" and mode_req == "org"

    for n in DIFF_INPUTS + ORG_INPUTS:
        if _given(inputs, n):
            if tier == "free":
                warnings.append("`%s` is ignored in the free tier" % n)
            elif (diff and n in DIFF_INPUTS) or (org_mode and n in ORG_INPUTS):
                pass
            else:
                warnings.append("`%s` is ignored with `mode: %s`"
                                % (n, "diff" if diff else "org" if org_mode else "scan"))
    gate_settings, on_error = None, gate.DEFAULT_ON_ERROR
    if tier == "free":
        for n in GATE_INPUTS:
            if _given(inputs, n):
                warnings.append("`%s` is ignored in the free tier (the free tier has no gate)" % n)
    elif diff:
        gs, errs = gate.diff_settings(inputs.get("fail_on"), inputs.get("fail_on_severity"),
                                      inputs.get("fail_on_judgeability_loss"))
        oe, e_oe = gate.parse_on_error(inputs.get("on_error"))
        input_errors += [e + "; nothing was checked" for e in errs + ([e_oe] if e_oe else [])]
        gate_settings = gs
        if oe:
            on_error = oe
    else:   # scan and paid org: the single-scan gate's words (org: RG BR-35, owner decision 2026-11-29)
        gs, errs = gate.settings(inputs.get("fail_on"), inputs.get("fail_on_severity"))
        oe, e_oe = gate.parse_on_error(inputs.get("on_error"))
        input_errors += [e + "; nothing was checked" for e in errs + ([e_oe] if e_oe else [])]
        if not errs:
            gate_settings = gs
        if oe:
            on_error = oe
        if _given(inputs, "fail-on-judgeability-loss"):
            warnings.append("`fail-on-judgeability-loss` is ignored: it applies to `mode: diff` only")
    if _given(inputs, "out-dir") and tier == "free":
        warnings.append("`out-dir` is ignored in the free tier (no machine-readable output)")
    keep_reports = False
    if _given(inputs, "keep-reports"):
        if tier == "free":
            warnings.append("`keep-reports` is ignored in the free tier (no machine-readable output)")
        elif not diff:
            warnings.append("`keep-reports` is ignored: it applies to `mode: diff` only (%s)"
                            % ("org always writes reports/<n>.json" if org_mode else "scan always writes report.json"))
    if diff:
        kr, e_kr = parse_keep_reports(inputs.get("keep_reports"))
        if e_kr:
            input_errors.append(e_kr + "; nothing was checked")
        keep_reports = bool(kr)
    on_licence_loss, e_oll = parse_on_licence_loss(inputs.get("on_licence_loss"))
    if e_oll:
        if tier == "paid":
            input_errors.append(e_oll + "; nothing was checked")
        else:
            warnings.append(e_oll + "; `free` was used")
        on_licence_loss = DEFAULT_ON_LICENCE_LOSS

    if diff:
        if _given(inputs, "path"):
            warnings.append("`path` is ignored with `mode: diff` (the trees are `base-path` and `head-path`)")
        trees, problems = select_diff_trees(ws, inputs)
        input_errors += [p + "; nothing was checked" for p in problems]
        if input_errors:
            trees = []
        return {"tier": tier, "mode_requested": mode_req, "mode": "diff", "tree": None, "tree_rel": None,
                "trees": trees, "name": name, "out_dir": (inputs.get("out_dir") or "").strip(),
                "gate": gate_settings, "keep_reports": keep_reports, "on_error": on_error,
                "on_licence_loss": on_licence_loss, "warnings": warnings, "input_errors": input_errors}

    if org_mode:
        if _given(inputs, "path"):
            warnings.append("`path` is ignored with `mode: org` (the trees are `repos` and `repos-file`)")
        return select_org(tier, mode_req, ws, inputs, name, warnings, input_errors, gate_settings, on_error,
                          on_licence_loss)

    tree, rel, problem = resolve_tree(ws, inputs.get("path"))
    if problem:
        if tier == "paid":
            input_errors.append(problem + "; nothing was checked")
        else:
            warnings.append(problem + "; nothing was checked")
    elif not os.path.isdir(os.path.join(tree, ".git")):
        warnings.append("the checked tree (%s) has no `.git` directory at its root: the detector treats it as not "
                        "version-controlled, which changes Codex's documented defaults"
                        % ("`" + rel + "`" if rel else "the workspace"))
    if input_errors:
        tree = None
    return {"tier": tier, "mode_requested": mode_req, "mode": "scan", "tree": tree, "tree_rel": rel if tree else None,
            "name": name, "out_dir": (inputs.get("out_dir") or "").strip() if tier == "paid" else "",
            "gate": gate_settings, "on_error": on_error, "on_licence_loss": on_licence_loss,
            "warnings": warnings, "input_errors": input_errors}


def select_org(tier, mode_req, ws, inputs, name, warnings, input_errors, gate_settings, on_error, on_licence_loss):
    """paid `mode: org` (build 5, T-7). `org_input` is what org.json records as the given input; `entries` how each
    entry was classified; `trees` the repositories to judge (input order; absolute real paths stay in the work
    directory only)."""
    max_repos, e_max = org.parse_max_repos(inputs.get("max_repos"))
    if e_max:
        input_errors.append(e_max + "; nothing was checked")
    repos = org.repos_lines(inputs.get("repos"))
    file_raw = (inputs.get("repos_file") or "").strip()
    file_entries = []
    if file_raw:
        text, problem = org.read_repos_file(ws, file_raw)
        if problem:
            input_errors.append(problem + "; nothing was checked")
        else:
            file_entries = org.file_lines(text)
    entries, trees, nested = [], [], []
    pairs = [(r, "repos") for r in repos] + [(r, "repos-file") for r in file_entries]
    if not pairs and not input_errors:
        input_errors.append("`mode: org` needs at least one repository path in `repos` or `repos-file` (blank lines "
                            "and, in the file, `#` lines do not count); nothing was checked")
    if pairs and max_repos:
        entries, trees, nested = org.classify(ws, pairs, max_repos)
        input_errors += [p + "; nothing was checked" for p in nested]
    if input_errors:
        trees = []
    return {"tier": tier, "mode_requested": mode_req, "mode": "org", "tree": None, "tree_rel": None,
            "trees": trees, "entries": entries,
            "org_input": {"repos": repos, "repos_file": file_raw or None, "repos_file_entries": file_entries,
                          "max_repos": max_repos},
            "name": name, "out_dir": (inputs.get("out_dir") or "").strip(), "gate": gate_settings,
            "on_error": on_error,
            "on_licence_loss": on_licence_loss, "warnings": warnings, "input_errors": input_errors}
