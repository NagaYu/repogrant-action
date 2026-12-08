"""The organisation-wide scan (paid, `mode: org`; BUSINESS-PHASE1-DESIGN.md §5, R-11; build 5, T-7).

Two parts:

  * parse_entries / parse_max_repos / classify: the inputs (§5.1, cases A and B). `repos` is a multi-line input, one
    path per line relative to the workspace (blank lines are skipped); `repos-file` is a file (relative to the
    workspace) with one path per line, blank lines and lines starting with `#` skipped. When both are given, the
    entries of `repos` come first, then the file's (RG J-69). classify() looks at the file system (select only).
  * build(): `repogrant.org-scan/v1`, a pure function of the recorded inputs (the entries and how select classified
    them) and the verdict JSON bytes of the judged repositories. No tree, clock, licence state or gate setting is read
    (I-2, I-3). Serialised like the detector's to_json (indent 2, sorted keys, ensure_ascii False, final newline).

Entry rules (§5.2 as the build-5 prompt states them; RG J-71 - J-74):
  * Each entry is a path relative to the workspace. Its real path (symlinks resolved) is computed first; if an
    earlier entry had the same real path, the entry is a `duplicate` (not judged again, not counted twice).
  * Otherwise the entry must be relative, resolve inside the workspace, be a directory and have a `.git` DIRECTORY at
    its root (the detector's own test; the build-4 J-55 rule). An entry that fails this is `failed` with a reason;
    the others go on.
  * The valid entries, in input order, are judged up to `max-repos` (default 100: a wrapper constant with no source,
    R-11); the rest are `skipped_over_limit` (not failed). Failed entries and duplicates do not use up the limit.
  * Two valid entries of which one is inside the other are an input error (design §5.1; the T-7 end condition): the
    outer tree's scan would read the inner one.
  * A judged repository whose detector run gives no verdict is `failed` (reason `no-verdict`), not an internal error
    of the run.

`repos[]` holds the judged repositories, sorted by total findings (descending), then by name (the entry as given,
ascending by code point). Repository n's verdict is `reports/<n>.json` (no repository name in a file name).
"""
import hashlib
import json
import os
import re

from . import diff

SCHEMA = "repogrant.org-scan/v1"
FILE_NAME = "org.json"
REPORTS_DIR = "reports"
DEFAULT_MAX_REPOS = 100            # R-11: the design's default, a wrapper constant with no source
NOT_JUDGEABLE = diff.NOT_JUDGEABLE
SEVERITIES = ("high", "medium", "info")
CHECKS = ("R1", "R2", "R3", "R4", "R5", "R6")
FAILED_REASONS = {
    "absolute-path": "the path is absolute; give it relative to the workspace",
    "outside-workspace": "the path resolves outside the workspace",
    "not-a-directory": "the path is not a directory",
    "git-not-a-directory": "the `.git` at its root is not a directory (a git worktree or a submodule checkout)",
    "no-git-directory": "there is no `.git` directory at its root",
    "no-verdict": "the detector did not produce a verdict for it",
}
REPORT_NAME = re.compile(r"^(0|[1-9][0-9]*)\.json$")


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------------------------------------------- inputs
def repos_lines(raw):
    """`repos`: one path per line, whitespace around it ignored, blank lines skipped."""
    return [s.strip() for s in (raw or "").splitlines() if s.strip()]


def file_lines(text):
    """`repos-file`: as `repos`, and lines starting with `#` (after leading whitespace) are skipped."""
    return [s.strip() for s in (text or "").splitlines() if s.strip() and not s.strip().startswith("#")]


def parse_max_repos(raw):
    """(n, error or None). Empty = DEFAULT_MAX_REPOS; otherwise a decimal integer >= 1."""
    s = (raw or "").strip()
    if not s:
        return DEFAULT_MAX_REPOS, None
    if not re.fullmatch(r"[0-9]+", s) or int(s) < 1:
        return None, "`max-repos` %r is not a whole number of 1 or more" % raw
    return int(s), None


def _inside(child, parent):
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def read_repos_file(ws, raw):
    """(text, problem or None). The file must be given relative to the workspace and be a file inside it."""
    raw = (raw or "").strip()
    if os.path.isabs(raw):
        return None, "`repos-file` %r must be relative to the workspace" % raw
    ws_real = os.path.realpath(ws)
    real = os.path.realpath(os.path.join(ws, raw))
    if not _inside(real, ws_real) or real == ws_real:
        return None, "`repos-file` %r is outside the workspace" % raw
    if not os.path.isfile(real):
        return None, "`repos-file` %r is not a file" % raw
    try:
        with open(real, "rb") as fh:
            return fh.read().decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "`repos-file` %r is not UTF-8 text" % raw
    except OSError as e:
        return None, "`repos-file` %r could not be read (%s)" % (raw, type(e).__name__)


def classify(ws, entries, max_repos):
    """entries: [(name, source)] in input order. Returns (classified entries, trees to judge, problems).

    classified: [{"index", "name", "source", "status": judge | failed | duplicate | skipped_over_limit,
                  "reason" (failed), "duplicate_of" (duplicate: the index of the first entry with that real path)}]
    trees: [{"index", "name", "tree"}] for the entries to judge, in input order (absolute real paths: select's own
           record, never written to org.json)."""
    ws_real = os.path.realpath(ws)
    seen, out, valid = {}, [], []
    for i, (name, source) in enumerate(entries):
        e = {"index": i, "name": name, "source": source}
        real = os.path.realpath(name if os.path.isabs(name) else os.path.join(ws, name))
        if real in seen:
            e.update(status="duplicate", duplicate_of=seen[real])
            out.append(e)
            continue
        seen[real] = i
        reason = None
        if os.path.isabs(name):
            reason = "absolute-path"
        elif not _inside(real, ws_real):
            reason = "outside-workspace"
        elif not os.path.isdir(real):
            reason = "not-a-directory"
        elif not os.path.isdir(os.path.join(real, ".git")):
            reason = "git-not-a-directory" if os.path.lexists(os.path.join(real, ".git")) else "no-git-directory"
        if reason:
            e.update(status="failed", reason=reason)
        else:
            e.update(status="judge")
            valid.append((e, real))
        out.append(e)
    problems = []
    for a, (ea, ra) in enumerate(valid):
        for eb, rb in valid[a + 1:]:
            if _inside(rb, ra) or _inside(ra, rb):
                outer, inner = (ea, eb) if _inside(rb, ra) else (eb, ea)
                problems.append("`%s` is inside `%s`: the repositories of `mode: org` must not be nested (the outer "
                                "scan would read the inner checkout)" % (inner["name"], outer["name"]))
    trees = []
    for e, real in valid:
        if len(trees) < max_repos:
            trees.append({"index": e["index"], "name": e["name"], "tree": real})
        else:
            e["status"] = "skipped_over_limit"
    return out, trees, problems


# ------------------------------------------------------------------------------------------------------- build
def _tools_of(f):
    if f.get("tool"):
        return [f["tool"]]
    return list(f.get("tools") or [])


def _repo_entry(e, data, doc):
    s = doc.get("summary") or {}
    tools = doc.get("tools") or {}
    return {
        "name": e["name"], "input_index": e["index"], "source": e["source"],
        "report_sha256": hashlib.sha256(data).hexdigest(),
        "target": doc.get("target"), "report_version": doc.get("report_version"),
        "tool_version": doc.get("tool_version"),
        "version_controlled": bool((doc.get("repo_facts") or {}).get("version_controlled")),
        "total_findings": int(s.get("total_findings", len(doc.get("findings") or []))),
        "findings_by_check": dict(s.get("findings_by_check") or {}),
        "findings_by_severity": dict(s.get("findings_by_severity") or {}),
        "not_judgeable_count": int(s.get("not_judgeable_count", len(doc.get("not_judgeable") or []))),
        "parse_problem_count": sum(len(t.get("parse_problems") or []) for t in tools.values()),
    }


def _worst(docs):
    """{tool: {dimension: {...}}} over the judged verdicts, by the §4.3 order table (diff.RANK; a proposal with no
    source). For each cell: `levels` = the distinct levels of the highest rank seen (sorted), `repo_count` = the
    repositories at that rank, `unordered_levels` = distinct levels the table does not rank, `not_judgeable_repos`."""
    acc = {}
    for doc in docs:
        for tool, t in (doc.get("tools") or {}).items():
            for c in t.get("authority") or []:
                dim, lvl = c.get("dimension"), c.get("level")
                a = acc.setdefault(tool, {}).setdefault(dim, {"ranked": [], "unordered": set(), "nj": 0})
                if lvl == NOT_JUDGEABLE:
                    a["nj"] += 1
                elif lvl in diff.RANK.get(dim, {}):
                    a["ranked"].append((diff.RANK[dim][lvl], lvl))
                else:
                    a["unordered"].add(str(lvl))
    out = {}
    for tool, dims in acc.items():
        for dim, a in dims.items():
            top = max((r for r, _l in a["ranked"]), default=None)
            at_top = [l for r, l in a["ranked"] if r == top]
            out.setdefault(tool, {})[dim] = {"levels": sorted(set(at_top)), "repo_count": len(at_top),
                                             "unordered_levels": sorted(a["unordered"]),
                                             "not_judgeable_repos": a["nj"]}
    return out


def build(input_record, entries, verdicts):
    """Returns (org document, [verdict bytes of repos[0], repos[1], ...]) - the second item is what goes to
    reports/<n>.json, unchanged (I-1).

    input_record: {"repos": [...], "repos_file": str | None, "repos_file_entries": [...], "max_repos": n}.
    entries: classify()'s list. verdicts: {index: verdict bytes | None} for the entries with status `judge`
    (None or bytes that are not a report_version 1.0 document -> failed, `no-verdict`)."""
    judged, failed, dups, skipped = [], [], [], []
    names = {e["index"]: e["name"] for e in entries}
    for e in entries:
        st = e["status"]
        base = {"name": e["name"], "input_index": e["index"], "source": e["source"]}
        if st == "duplicate":
            dups.append(dict(base, duplicate_of=e["duplicate_of"], duplicate_of_name=names[e["duplicate_of"]]))
        elif st == "skipped_over_limit":
            skipped.append(base)
        elif st == "failed":
            failed.append(dict(base, reason=e["reason"], detail=FAILED_REASONS[e["reason"]]))
        else:
            data = verdicts.get(e["index"])
            doc = None
            if data is not None:
                try:
                    doc = json.loads(data.decode("utf-8"))
                    if not isinstance(doc, dict) or doc.get("report_version") != "1.0":
                        doc = None
                except ValueError:
                    doc = None
            if doc is None:
                failed.append(dict(base, reason="no-verdict", detail=FAILED_REASONS["no-verdict"]))
            else:
                judged.append((_repo_entry(e, data, doc), doc, data))
    judged.sort(key=lambda x: (-x[0]["total_findings"], x[0]["name"]))
    repos = []
    for n, (r, _doc, _data) in enumerate(judged):
        repos.append(dict(r, report="%s/%d.json" % (REPORTS_DIR, n)))
    docs = [d for _r, d, _b in judged]

    by_sev, by_check, by_tool = {}, {}, {}
    cross = total = nj = pp = 0
    for doc in docs:
        for f in doc.get("findings") or []:
            total += 1
            by_sev[f.get("severity")] = by_sev.get(f.get("severity"), 0) + 1
            by_check[f.get("check")] = by_check.get(f.get("check"), 0) + 1
            ts = _tools_of(f)
            if not f.get("tool"):
                cross += 1
            for t in ts:
                by_tool[t] = by_tool.get(t, 0) + 1
        nj += len(doc.get("not_judgeable") or [])
        pp += sum(len(t.get("parse_problems") or []) for t in (doc.get("tools") or {}).values())
    labels = {}
    for doc in docs:
        for k, t in (doc.get("tools") or {}).items():
            labels.setdefault(k, t.get("label") or k)
    counts = {"requested": len(entries), "judged": len(repos), "failed": len(failed), "duplicates": len(dups),
              "skipped_over_limit": len(skipped)}
    return {
        "schema": SCHEMA,
        "input": {"repos": list(input_record.get("repos") or []), "repos_file": input_record.get("repos_file"),
                  "repos_file_entries": list(input_record.get("repos_file_entries") or []),
                  "max_repos": input_record.get("max_repos")},
        "counts": counts,
        "totals": {
            "total_findings": total,
            "findings_by_severity": by_sev,
            "findings_by_check": by_check,
            "findings_by_tool": by_tool,
            "cross_tool_findings": cross,
            "not_judgeable_count": nj,
            "parse_problem_count": pp,
            "repos_with_findings": sum(1 for r in repos if r["total_findings"]),
            "worst_by_tool": _worst(docs),
        },
        "tool_labels": labels,
        "repos": repos,
        "failed": failed,
        "duplicates": dups,
        "skipped_over_limit": skipped,
    }, [b for _r, _d, b in judged]
