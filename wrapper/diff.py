"""The semantic diff of two verdicts (paid, `mode: diff`; BUSINESS-PHASE1-DESIGN.md §4.3-§4.5, R-8, R-9; T-6).

A pure function of the two verdict JSON documents (their bytes; either side may be missing when the detector did not
produce a verdict for it). It never reads a tree, a clock, the licence state or the gate settings: the gate is
applied by wrapper/gate.py on top of this document (I-3).

Cells (tool x dimension; `level`, `consent_required`, `source`) are classified as (§4.3):
  escalation           level higher in the order table; or level equal and consent_required true -> false
  reduction            level lower in the order table;  or level equal and consent_required false -> true
  judgeability-lost    judgeable -> `not-judgeable`
  judgeability-gained  `not-judgeable` -> judgeable
  changed-unordered    level changed and either value is not in the order table (RG J-54 adds: two different values
                       of equal rank, a consent change other than true <-> false, a cell present on one side only)
  source-only          level and consent_required equal, only `source` changed
  (nothing)            all three equal (rationale / evidence differences are not classified)
`not-judgeable` never takes part in escalation / reduction.

ORDER below is the design's §4.3 table. **It is a proposal with no source**: the detector's level vocabulary
(authority.py, defaults.py) ranked, by the wrapper's authors, along the register's descriptions (SEMANTICS.md) from
"the agent can do less without a person's consent" to "more". It is the wrapper's data; the detector's vocabulary is
not changed. A value the table does not know (for example from a future detector) can only give `changed-unordered`,
never a reduction.

Findings (§4.4, R-9): paired by wrapper/identity.py's key (check, class, tool or "", dimension or ""), duplicates in
verdict order by occurrence. A pair is the same when severity, title, tools and the set of evidence (file, locator) are
the same (detail and excerpt are not compared); otherwise it is `changed` (with `severity_up` / `severity_down`).
Unpaired head findings are `added`, unpaired base findings `removed`.
not_judgeable entries, parse problems and the surfaces read are compared as multisets of their keys.
When one side has no verdict, `compared` is false, `analysis_failed` names the side and `summary.analysis_failure` is
"base" or "head" (the same record for either side; RG BR-26).

Serialised like the detector's to_json (indent 2, sorted keys, ensure_ascii False, final newline). No time, no
randomness, no absolute path, no licence data (I-2).
"""
import hashlib
import json

from . import identity

SCHEMA = "repogrant.diff/v1"
FILE_NAME = "diff.json"
NOT_JUDGEABLE = "not-judgeable"
SIDES = ("base", "head")

# The detector's TOOL_ORDER and DIMENSION_ORDER (model.py; the verdict's `tools` object is serialised with sorted keys,
# so the order is restated here). Tools or dimensions not listed come after these, in string order.
TOOL_ORDER = ("claude_code", "codex", "cursor", "copilot", "gemini_cli")
DIMENSION_ORDER = ("command_execution", "filesystem_read", "filesystem_write", "network_egress", "secret_reach",
                   "auto_approval")

CLASSES = ("escalation", "reduction", "judgeability-lost", "judgeability-gained", "changed-unordered", "source-only")
LISTED = {"escalation": "escalations", "reduction": "reductions", "judgeability-lost": "judgeability_lost",
          "judgeability-gained": "judgeability_gained", "changed-unordered": "changed_unordered"}
SEVERITY_RANK = {"high": 0, "medium": 1, "info": 2}       # lower = more severe (the detector's SEVERITY_RANK)

# §4.3 order table (R-8). PROPOSAL, NO SOURCE (see the module docstring). Low -> high; values in one inner tuple have
# equal rank. Not in the table (-> changed-unordered): filesystem_write `depends-on-vcs` (a defaults-table word that
# the detector resolves to `workspace` or `none`), network_egress `firewall+recommended-allowlist (platform-side)`
# and `sandbox-configured`.
ORDER = {
    "command_execution": (("blocked",), ("consent-required",), ("conditional",), ("unrestricted",)),
    "filesystem_read": (("workspace",), ("workspace+additional",), ("unrestricted",)),
    "filesystem_write": (("none",), ("workspace / consent-required",), ("workspace",), ("workspace+additional",),
                         ("unrestricted",)),
    "network_egress": (("off",), ("reachable-on-consent",), ("on",)),
    "secret_reach": (("reduced",), ("reachable",)),
    "auto_approval": (("none",), ("ask (MCP)",), ("present-trust-gated", "present-runmode-gated"), ("present",)),
}
RANK = {dim: {v: i for i, group in enumerate(groups) for v in group} for dim, groups in ORDER.items()}


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _ordered(keys, order):
    known = [k for k in order if k in keys]
    return known + sorted(k for k in keys if k not in order)


# ------------------------------------------------------------------------------------------------------------ cells
def _cell_view(c):
    return {"level": c.get("level"), "consent_required": c.get("consent_required"), "source": c.get("source")}


def classify(dimension, b, h):
    """(class or None, basis) for one cell; b and h are {level, consent_required, source} or None (missing)."""
    if b is None or h is None:
        return "changed-unordered", "present on one side only"
    bl, hl = b["level"], h["level"]
    b_nj, h_nj = bl == NOT_JUDGEABLE, hl == NOT_JUDGEABLE
    if not b_nj and h_nj:
        return "judgeability-lost", "judgeability"
    if b_nj and not h_nj:
        return "judgeability-gained", "judgeability"
    if bl != hl:
        rank = RANK.get(dimension, {})
        if bl not in rank or hl not in rank:
            return "changed-unordered", "level not in the order table"
        if rank[hl] > rank[bl]:
            return "escalation", "level"
        if rank[hl] < rank[bl]:
            return "reduction", "level"
        return "changed-unordered", "different levels of equal rank"
    bc, hc = b["consent_required"], h["consent_required"]
    if bc != hc:
        if bc is True and hc is False:
            return "escalation", "consent"
        if bc is False and hc is True:
            return "reduction", "consent"
        return "changed-unordered", "consent changed other than true <-> false"
    if b["source"] != h["source"]:
        return "source-only", "source"
    return None, None


def _cells(report):
    """{(tool, dimension): cell dict} and the tool -> label map."""
    out, labels = {}, {}
    for t, v in ((report or {}).get("tools") or {}).items():
        labels[t] = v.get("label") or t
        for c in v.get("authority") or []:
            out[(t, c.get("dimension"))] = c
    return out, labels


def compare_cells(base, head):
    bc, bl = _cells(base)
    hc, hl = _cells(head)
    tools = _ordered(set(t for t, _ in bc) | set(t for t, _ in hc), TOOL_ORDER)
    changes = []
    for t in tools:
        dims = _ordered(set(d for tt, d in bc if tt == t) | set(d for tt, d in hc if tt == t), DIMENSION_ORDER)
        for d in dims:
            b, h = bc.get((t, d)), hc.get((t, d))
            cls, basis = classify(d, _cell_view(b) if b else None, _cell_view(h) if h else None)
            if cls is None:
                continue
            changes.append({"tool": t, "dimension": d, "class": cls, "basis": basis,
                            "base": _cell_view(b) if b else None, "head": _cell_view(h) if h else None,
                            "base_evidence": (b or {}).get("evidence") or [],
                            "head_evidence": (h or {}).get("evidence") or [],
                            "head_rationale": (h or {}).get("rationale", "")})
    labels = dict(bl)
    labels.update(hl)
    return changes, tools, labels


# --------------------------------------------------------------------------------------------------------- findings
def _evidence_set(f):
    return sorted({(str(e.get("file") or ""), str(e.get("locator") or "")) for e in f.get("evidence") or []})


def differences(b, h):
    """The compared fields (§4.4) that differ between a paired base and head finding."""
    out = []
    if b.get("severity") != h.get("severity"):
        out.append("severity")
    if b.get("title") != h.get("title"):
        out.append("title")
    if list(b.get("tools") or []) != list(h.get("tools") or []):
        out.append("tools")
    if _evidence_set(b) != _evidence_set(h):
        out.append("evidence")
    return out


def pair(base_items, head_items, keyfn):
    """Pairs two lists by key, duplicates in list order (§4.4). Returns (pairs [(bi, hi)] in head order,
    unpaired base indices, unpaired head indices), all in their list's order."""
    pool = {}
    for i, x in enumerate(base_items):
        pool.setdefault(keyfn(x), []).append(i)
    pairs, used, head_only = [], set(), []
    for j, x in enumerate(head_items):
        q = pool.get(keyfn(x))
        if q:
            i = q.pop(0)
            pairs.append((i, j))
            used.add(i)
        else:
            head_only.append(j)
    base_only = [i for i in range(len(base_items)) if i not in used]
    return pairs, base_only, head_only


def _fkey(f):
    return tuple(identity.key(f))


def match_findings(base, head):
    """{"pairs": [(bi, hi, [differences])], "removed": [bi], "added": [hi]} over the two verdicts' findings."""
    bf, hf = (base or {}).get("findings") or [], (head or {}).get("findings") or []
    pairs, removed, added = pair(bf, hf, _fkey)
    return {"pairs": [(i, j, differences(bf[i], hf[j])) for i, j in pairs], "removed": removed, "added": added}


def severity_move(b, h):
    """'up' (head more severe), 'down', or None. Unknown severities do not move."""
    rb, rh = SEVERITY_RANK.get(b.get("severity")), SEVERITY_RANK.get(h.get("severity"))
    if rb is None or rh is None or rb == rh:
        return None
    return "up" if rh < rb else "down"


def compare_findings(base, head):
    bf, hf = (base or {}).get("findings") or [], (head or {}).get("findings") or []
    m = match_findings(base, head)
    bocc, hocc = identity.occurrences(bf), identity.occurrences(hf)
    changed, unchanged = [], 0
    for i, j, diffs in m["pairs"]:
        if not diffs:
            unchanged += 1
            continue
        mv = severity_move(bf[i], hf[j])
        changed.append({"key": identity.key(hf[j]), "occurrence": hocc[j], "base_occurrence": bocc[i],
                        "differences": diffs, "severity_up": mv == "up", "severity_down": mv == "down",
                        "base": bf[i], "head": hf[j]})
    return {"added": [hf[j] for j in m["added"]], "removed": [bf[i] for i in m["removed"]], "changed": changed,
            "unchanged_count": unchanged}


# -------------------------------------------------------------------------- not-judgeable, parse problems, surfaces
def _nj_key(x):
    return (str(x.get("tool") or ""), str(x.get("kind") or ""), str(x.get("dimension") or x.get("file") or ""))


def _parse_problems(report):
    out = []
    for t, v in ((report or {}).get("tools") or {}).items():
        for p in v.get("parse_problems") or []:
            out.append({"tool": t, "file": p.get("file"), "reason": p.get("reason")})
    return out


def _surfaces(report):
    out = []
    for t, v in ((report or {}).get("tools") or {}).items():
        for s in v.get("surfaces") or []:
            if s.get("present"):
                out.append({"tool": t, "file": s.get("file"), "kind": s.get("kind"), "parsed": s.get("parsed")})
    return out


def _multiset_diff(b_items, h_items, keyfn):
    _pairs, removed, added = pair(b_items, h_items, keyfn)
    return {"added": [h_items[j] for j in added], "removed": [b_items[i] for i in removed]}


def _tool_sorted(items):
    pos = {t: i for i, t in enumerate(TOOL_ORDER)}
    return sorted(items, key=lambda x: (pos.get(x.get("tool"), len(pos)), str(x.get("tool") or "")))


# ------------------------------------------------------------------------------------------------------------ build
def _load(data):
    """(verdict dict or None, sha256 hex or None). data: bytes, or None for a side with no verdict."""
    if data is None:
        return None, None
    doc = json.loads(data.decode("utf-8"))
    if not isinstance(doc, dict) or doc.get("report_version") != "1.0":
        raise ValueError("not a report_version 1.0 verdict")
    return doc, hashlib.sha256(data).hexdigest()


def _header(doc, sha):
    if doc is None:
        return None
    return {"target": doc.get("target"), "report_version": doc.get("report_version"),
            "tool_version": doc.get("tool_version"), "report_sha256": sha,
            "version_controlled": (doc.get("repo_facts") or {}).get("version_controlled")}


def build(base_bytes, head_bytes):
    """The repogrant.diff/v1 document. Either side may be None (its analysis failed); both None is a caller error
    (no diff is made then). Raises ValueError if a side is not a report_version 1.0 verdict."""
    base, bsha = _load(base_bytes)
    head, hsha = _load(head_bytes)
    if base is None and head is None:
        raise ValueError("no verdict on either side")
    compared = base is not None and head is not None
    doc = {"schema": SCHEMA, "base": _header(base, bsha), "head": _header(head, hsha), "compared": compared,
           "analysis_failed": {"base": base is None, "head": head is None}}
    if compared:
        changes, tools, labels = compare_cells(base, head)
        findings = compare_findings(base, head)
        nj = _multiset_diff(base.get("not_judgeable") or [], head.get("not_judgeable") or [], _nj_key)
        pp = _multiset_diff(_parse_problems(base), _parse_problems(head), lambda x: (x["tool"], str(x["file"])))
        sf = _multiset_diff(_surfaces(base), _surfaces(head),
                            lambda x: (x["tool"], str(x["file"]), str(x["kind"])))
        bvc = (base.get("repo_facts") or {}).get("version_controlled")
        hvc = (head.get("repo_facts") or {}).get("version_controlled")
        context = [] if bvc == hvc else [{"kind": "version_controlled", "base": bvc, "head": hvc}]
    else:
        changes, tools, labels = [], [], {}
        findings = {"added": [], "removed": [], "changed": [], "unchanged_count": 0}
        nj = pp = sf = None
        context = []
    empty = {"added": [], "removed": []}
    counts = {c: sum(1 for x in changes if x["class"] == c) for c in CLASSES}
    by_tool = {t: {c: sum(1 for x in changes if x["tool"] == t and x["class"] == c) for c in CLASSES} for t in tools}
    doc.update({
        "context_changes": context,
        "counts": counts,
        "counts_by_tool": by_tool,
        "tool_labels": {t: labels.get(t, t) for t in tools},
        "source_only_count": counts["source-only"],
        "findings": {"added": findings["added"], "removed": findings["removed"], "changed": findings["changed"]},
        "not_judgeable": nj or empty,
        "parse_problems": {k: _tool_sorted(v) for k, v in (pp or empty).items()},
        "surfaces": {k: _tool_sorted(v) for k, v in (sf or empty).items()},
    })
    for cls, name in LISTED.items():
        doc[name] = [x for x in changes if x["class"] == cls]
    doc["summary"] = {
        "escalation_count": counts["escalation"], "reduction_count": counts["reduction"],
        "judgeability_lost_count": counts["judgeability-lost"],
        "judgeability_gained_count": counts["judgeability-gained"],
        "changed_unordered_count": counts["changed-unordered"], "source_only_count": counts["source-only"],
        "findings_added": len(findings["added"]), "findings_removed": len(findings["removed"]),
        "findings_changed": len(findings["changed"]), "findings_unchanged": findings["unchanged_count"],
        "parse_problems_added": len(doc["parse_problems"]["added"]),
        "parse_problems_removed": len(doc["parse_problems"]["removed"]),
        # RG BR-26 (J-56 changed by the owner, 2026-11-28): the side whose detector gave no verdict, base or head
        # alike; non-null means the two trees were not compared (the counts above are then all 0, not "no change").
        "analysis_failure": None if compared else ("base" if base is None else "head"),
    }
    return doc
