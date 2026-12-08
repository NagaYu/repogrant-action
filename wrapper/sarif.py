"""SARIF 2.1.0 (paid; BUSINESS-PHASE1-DESIGN.md §3.5, FP design §4.3; T-3).

  rules    one per class: RG-R1 .. RG-R6. Texts from the "Checks" list of the published README (NagaYu/repogrant
           main 2da116d, README.md blob e715df76401f209295805a4edb21d2b3be91a7f4; the design calls it "the R1-R6
           table": it is a bullet list), with the Markdown emphasis removed.
  results  one per entry of the verdict's `findings`, in verdict order. `level` from the severity only
           (high -> error, medium -> warning, info -> note; anything else -> note). Never from `fail-on` (I-3).
  location the first evidence entry whose file is in the tree (not `<docs>`): the first line on which its
           `excerpt` occurs in that file (`properties.location_method: "excerpt-text-search"`), line 1 if it does
           not occur (`location_found: false`). Further in-tree evidence goes to `relatedLocations`, found the
           same way. A finding whose evidence is `<docs>` only has no `locations` (U-10, recorded in
           BUSINESS-PHASE2-2.md §5). `<docs>` evidence is always copied to `properties.evidence_docs`.
  partialFingerprints  {"repograntIdentity/v1": sha256 of the identity key (check, class, tool, dimension) plus
           its occurrence} (wrapper/identity.py, shared with the diff, T-6; J-22).
  limits   GitHub code scanning: 25,000 results per run and 10 MB per upload. Both are checked; the 10 MB is
           applied to the uncompressed file (GitHub's limit is on the gzip-compressed file; this is conservative).
           Over a limit the lightest results are dropped deterministically (keep error, then warning, then note;
           verdict order within a level) and `run.properties.truncated` records how many (FP §4.3).

The document is a function of the verdict, the tree's path in the workspace (`path`) and, for line numbers
only, the text of the evidence files in the tree the verdict was made from. No clock, no licence data, no
absolute path, no gate setting.

`mode: diff` (build 4, T-6; design §4.5): build_diff() makes the head verdict's SARIF as above (same results, same
order, same fingerprints) and adds `baselineState` from the finding pairing of wrapper/diff.py (§4.4):
  new        added in head, or paired and the severity went up (escalation of the finding)
  unchanged  paired and the same
  updated    paired and changed otherwise (title, tools, evidence; or the severity went down)
  absent     appended results, built from the BASE verdict (locations in the base tree): each removed finding, and
             the base side of each pair whose severity went down (reduction). Their fingerprint is
             sha256(key + [occurrence, "absent"]) so that no two results of the run share one (J-22).
GitHub code scanning uses only `primaryLocationLineHash` to track results across runs (BUSINESS-PHASE2-2.md §5,
U-10); whether it reads `baselineState`, and how it shows `absent` results, is not measured (RG J-60).
"""
import json
import os
from urllib.parse import quote

from . import diff as D
from . import identity

SCHEMA_URI = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
FILE_NAME = "repogrant.sarif"
MAX_RESULTS = 25000
MAX_BYTES = 10_000_000
MAX_SEARCH_BYTES = 8 * 1024 * 1024    # a wrapper constant: larger evidence files are not searched (line 1)
LOCATION_METHOD = "excerpt-text-search"
FINGERPRINT_KEY = "repograntIdentity/v1"
LEVEL = {"high": "error", "medium": "warning", "info": "note"}
LEVEL_RANK = {"error": 0, "warning": 1, "note": 2}

CLASSES = ("R1", "R2", "R3", "R4", "R5", "R6")
RULE_SHORT = {
    "R1": "hook / auto-run execution surface",
    "R2": "pre-approval overreach",
    "R3": "cross-tool divergence",
    "R4": "silence-is-not-safety",
    "R5": "secret-reach composition",
    "R6": "unpinned execution supply chain",
}
RULE_FULL = {
    "R1": "Claude Code repo hooks run with no trust prompt under `claude -p`/CI; Codex repo hooks are per-hash "
          "trust-gated (lower severity); a Gemini `trust: true` server bypasses all confirmations; a Cursor "
          "`terminalAllowlist`/`autoRun: true` auto-runs.",
    "R2": "Allowlist breadth resolved semantically (`Bash(git:*)` auto-approves every `git`; the docs call Bash "
          "arg-constraints \"fragile\" and \"not a security boundary\").",
    "R3": "The same repo grants materially different authority to different tools, plus instruction-file "
          "contradictions.",
    "R4": "Where the repo is silent, the documented default grants more than it looks (Gemini honors `.gemini/` + "
          "`.env` by default with Folder Trust off; Codex defaults to `workspace-write` in a version-controlled "
          "folder).",
    "R5": "read-secret ∧ (network egress ∨ write-outside) = a composed exfiltration path.",
    "R6": "`npx -y pkg`, `pkg@latest`, unpinned `uvx`, `pnpm dlx`/`yarn dlx`/`bunx`, `pip install git+…`, "
          "`curl … | bash` in MCP launch specs and hooks.",
}


def level(f):
    return LEVEL.get(f.get("severity"), "note")


def tree_reader(tree):
    """A function rel_path -> text or None, reading only regular files inside `tree` (the real path the detector
    was given), at most MAX_SEARCH_BYTES. Symbolic links that leave the tree are not followed."""
    root = os.path.realpath(tree) if tree else None
    cache = {}

    def read(rel):
        if root is None or not rel or rel.startswith("<"):
            return None
        if rel in cache:
            return cache[rel]
        text = None
        p = os.path.realpath(os.path.join(root, *rel.split("/")))
        if (p == root or p.startswith(root.rstrip(os.sep) + os.sep)) and os.path.isfile(p):
            try:
                if os.path.getsize(p) <= MAX_SEARCH_BYTES:
                    with open(p, "rb") as fh:
                        text = fh.read().decode("utf-8", "replace")
            except OSError:
                text = None
        cache[rel] = text
        return text
    return read


def excerpt_line(text, excerpt):
    """The 1-based line on which `excerpt` first occurs in `text`, or None."""
    if text is None or not excerpt:
        return None
    i = text.find(excerpt)
    if i < 0:
        return None
    return text.count("\n", 0, i) + 1


def _uri(tree_rel, rel):
    return quote(((tree_rel + "/") if tree_rel else "") + rel, safe="/")


def _location(e, tree_rel, read):
    line = excerpt_line(read(e.get("file")), e.get("excerpt") or "")
    loc = {"physicalLocation": {"artifactLocation": {"uri": _uri(tree_rel, e["file"])},
                                "region": {"startLine": line or 1}}}
    if e.get("locator"):
        loc["message"] = {"text": e["locator"]}
    return loc, line is not None


def _tools(f):
    return f["tool"] if f.get("tool") else ", ".join(f.get("tools") or []) or "-"


def message(f):
    msg = f.get("title", "")
    if f.get("detail"):
        msg += " — " + f["detail"]
    return msg + " [tool: %s]" % _tools(f)


def rules():
    out = []
    for c in CLASSES:
        out.append({"id": "RG-" + c, "name": "RepoGrant" + c,
                    "shortDescription": {"text": "%s — %s" % (c, RULE_SHORT[c])},
                    "fullDescription": {"text": RULE_FULL[c]},
                    "defaultConfiguration": {"level": "warning"},
                    "properties": {"check": c}})
    return out


def result(f, occurrence, tree_rel, read):
    check = f.get("check")
    ev = f.get("evidence") or []
    in_tree = [e for e in ev if e.get("file") and not str(e["file"]).startswith("<")]
    docs = [e for e in ev if str(e.get("file") or "").startswith("<")]
    props = {"check": check, "class": f.get("class"), "severity": f.get("severity"), "title": f.get("title", ""),
             "detail": f.get("detail", ""), "evidence": ev,
             "identity_key": identity.key(f), "identity_key_sha256": identity.key_sha256(f),
             "occurrence": occurrence}
    for k in ("tool", "tools", "dimension"):
        if k in f:
            props[k] = f[k]
    r = {"ruleId": "RG-%s" % check, "level": level(f), "message": {"text": message(f)},
         "partialFingerprints": {FINGERPRINT_KEY: identity.fingerprint(f, occurrence)}}
    if check in CLASSES:
        r["ruleIndex"] = CLASSES.index(check)
    if in_tree:
        loc, found = _location(in_tree[0], tree_rel, read)
        r["locations"] = [loc]
        props["location_method"] = LOCATION_METHOD
        props["location_found"] = found
        related = []
        for n, e in enumerate(in_tree[1:], 1):
            rl, rfound = _location(e, tree_rel, read)
            rl["id"] = n
            rl.setdefault("properties", {})["location_found"] = rfound
            related.append(rl)
        if related:
            r["relatedLocations"] = related
    else:
        props["location_method"] = "none (evidence is <docs> only)"
    if docs:
        props["evidence_docs"] = [{k: e[k] for k in ("excerpt", "locator", "url") if e.get(k)} for e in docs]
    r["properties"] = props
    return r


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def build(report, tree_rel="", read=None):
    read = read or (lambda _rel: None)
    findings = report.get("findings") or []
    occ = identity.occurrences(findings)
    results = [result(f, o, tree_rel or "", read) for f, o in zip(findings, occ)]
    doc = {"$schema": SCHEMA_URI, "version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "RepoGrant", "version": str(report.get("tool_version", "")),
                            "rules": rules()}},
        "results": results,
        "properties": {"report_version": report.get("report_version"), "target": report.get("target"),
                       "location_method": LOCATION_METHOD, "truncated": {"dropped": 0}},
    }]}
    return cap(doc)


def cap(doc, max_results=MAX_RESULTS, max_bytes=MAX_BYTES):
    run = doc["runs"][0]
    res = run["results"]
    if len(res) <= max_results and len(dumps(doc).encode("utf-8")) <= max_bytes:
        return doc
    order = sorted(range(len(res)), key=lambda i: (LEVEL_RANK.get(res[i]["level"], 3), i))

    def keep(n):
        kept = sorted(order[:n])
        props = dict(run["properties"], truncated={
            "dropped": len(res) - n, "kept": n,
            "reason": "GitHub code scanning limits (%d results per run, %d bytes per file)" % (max_results,
                                                                                            max_bytes)})
        return dict(doc, runs=[dict(run, results=[res[i] for i in kept], properties=props)])

    lo, hi = 0, min(len(res), max_results)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(dumps(keep(mid)).encode("utf-8")) <= max_bytes:
            lo = mid
        else:
            hi = mid - 1
    return keep(lo)


def build_diff(head, head_rel, head_read, base, base_rel, base_read):
    """The head's SARIF with baselineState (see the module docstring). base None (its analysis failed): the head's
    SARIF without baselineState (nothing to compare with), marked in run.properties.diff."""
    head_read = head_read or (lambda _rel: None)
    base_read = base_read or (lambda _rel: None)
    hf = head.get("findings") or []
    hocc = identity.occurrences(hf)
    results = [result(f, o, head_rel or "", head_read) for f, o in zip(hf, hocc)]
    run_diff = {"compared": base is not None}
    if base is not None:
        bf = base.get("findings") or []
        bocc = identity.occurrences(bf)
        m = D.match_findings(base, head)
        states = {j: ("new", "added") for j in m["added"]}
        absent = [(i, "removed") for i in m["removed"]]
        for i, j, diffs in m["pairs"]:
            if not diffs:
                states[j] = ("unchanged", "unchanged")
                continue
            mv = D.severity_move(bf[i], hf[j])
            states[j] = ("new", "changed (severity up)") if mv == "up" else (
                "updated", "changed (severity down)" if mv == "down" else "changed")
            if mv == "down":
                absent.append((i, "changed (severity down): base side"))
        for j, r in enumerate(results):
            r["baselineState"], r["properties"]["diff"] = states[j]
        for i, why in sorted(absent):
            r = result(bf[i], bocc[i], base_rel or "", base_read)
            r["baselineState"] = "absent"
            r["partialFingerprints"] = {FINGERPRINT_KEY: identity._sha(identity.key(bf[i]) + [bocc[i], "absent"])}
            r["properties"]["diff"] = why
            r["properties"]["side"] = "base"
            results.append(r)
        run_diff["absent_results"] = len(absent)
    doc = {"$schema": SCHEMA_URI, "version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "RepoGrant", "version": str(head.get("tool_version", "")),
                            "rules": rules()}},
        "results": results,
        "properties": {"report_version": head.get("report_version"), "target": head.get("target"),
                       "location_method": LOCATION_METHOD, "truncated": {"dropped": 0}, "diff": run_diff},
    }]}
    return cap(doc)
