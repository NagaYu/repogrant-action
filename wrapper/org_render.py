"""Step ④ render for `mode: org` (paid; BUSINESS-PHASE1-DESIGN.md §5.2; build 5, T-7).

Summary, in this order (as the scan's and the diff's):
  1. header and tier band  - licence-derived text (render.licence_lines), the output paths
  2. gate                  - the settings and the result, as the scan's (the single-scan gate's words, applied to each
                             judged repository; RG BR-35), and every repository that hits, with its row, name and
                             number of hits; with the gate applied, every repository with no verdict (counted against
                             the gate, RG A-1)
  3. notes                 - warnings, input errors, internal errors
  4. body                  - a pure function of org.json:
       the totals (always: by severity, by class R1-R6, by tool, not judgeable, parse problems) and the worst level
       per tool and dimension; the judged repositories in org.json's order (total findings descending, then name),
       all of them up to REPO_LIST_LIMIT, otherwise the first REPO_LIST_LIMIT and the number of the others; then every
       failed, duplicate and over-the-limit entry with its name and reason.
     Only if the body would pass GitHub's summary size limit are the failed / duplicate / over-the-limit lists cut
     (halving, never below render.LIST_FLOOR) with the number left out; the counts stay complete (RG J-78).
No annotations of findings in `mode: org`; no SARIF, no JUnit. Operational warnings (inputs, internal errors, the
licence) are annotations as in the other modes.
"""
from . import diff, gate, gh, org, render

REPO_LIST_LIMIT = 50      # build-5 prompt (no source)


def _label(doc, t):
    return (doc.get("tool_labels") or {}).get(t) or t


def headline(doc):
    c, t = doc["counts"], doc["totals"]
    return ("**%d of %d repositor%s judged; %d finding(s) in all** (failed %d, duplicates %d, over the limit %d).\n"
            % (c["judged"], c["requested"], "y" if c["requested"] == 1 else "ies", t["total_findings"], c["failed"],
               c["duplicates"], c["skipped_over_limit"]))


def _row(keys, d):
    return " | ".join(str(d.get(k, 0)) for k in keys)


def totals(doc):
    t = doc["totals"]
    sev = list(org.SEVERITIES) + sorted(k for k in t["findings_by_severity"] if k not in org.SEVERITIES)
    chk = list(org.CHECKS) + sorted(k for k in t["findings_by_check"] if k not in org.CHECKS)
    out = "\n### Totals\n\n"
    out += "| Findings | %s |\n|---|%s\n| %d | %s |\n" % (" | ".join(gh.md(s) for s in sev), "---|" * len(sev),
                                                          t["total_findings"], _row(sev, t["findings_by_severity"]))
    out += "\n| Class | %s |\n|---|%s\n| Findings | %s |\n" % (" | ".join(gh.md(c) for c in chk), "---|" * len(chk),
                                                                _row(chk, t["findings_by_check"]))
    tools = diff._ordered(set(t["findings_by_tool"]), diff.TOOL_ORDER)
    if tools:
        out += "\n| Tool | Findings naming it |\n|---|---|\n"
        for k in tools:
            out += "| %s | %d |\n" % (gh.md(_label(doc, k)), t["findings_by_tool"][k])
        out += ("\nA cross-tool finding (%d in all) counts once for each tool it names, so the tool column can add "
                "up to more than the total.\n" % t["cross_tool_findings"])
    out += ("\nNot judgeable: **%d** item(s). Parse problems: **%d**. Repositories with at least one finding: "
            "**%d** of %d judged.\n" % (t["not_judgeable_count"], t["parse_problem_count"], t["repos_with_findings"],
                                       doc["counts"]["judged"]))
    return out


def worst_table(doc):
    w = doc["totals"].get("worst_by_tool") or {}
    if not w:
        return ""
    tools = diff._ordered(set(w), diff.TOOL_ORDER)
    dims = diff._ordered({d for t in w.values() for d in t}, diff.DIMENSION_ORDER)
    out = ("\n### Worst level per tool and dimension\n\nThe highest level seen across the judged repositories, by the "
           "diff's order table (a proposal with no source); `×n` = repositories at that level.\n\n")
    out += "| Tool | %s |\n|---|%s\n" % (" | ".join(gh.code(d) for d in dims), "---|" * len(dims))
    for t in tools:
        cells = []
        for d in dims:
            c = w[t].get(d)
            if c is None:
                cells.append("—")
                continue
            parts = []
            if c["levels"]:
                parts.append("%s ×%d" % (" = ".join(gh.code(l) for l in c["levels"]), c["repo_count"]))
            if c["unordered_levels"]:
                parts.append("not ranked: %s" % ", ".join(gh.code(l) for l in c["unordered_levels"]))
            if c["not_judgeable_repos"]:
                parts.append("not judgeable ×%d" % c["not_judgeable_repos"])
            cells.append("; ".join(parts) or "—")
        out += "| %s | %s |\n" % (gh.md(_label(doc, t)), " | ".join(cells))
    return out


def repo_table(doc):
    repos = doc.get("repos") or []
    out = "\n### Repositories (%d judged)\n\n" % len(repos)
    if not repos:
        return out + "None.\n"
    shown = repos[:REPO_LIST_LIMIT]
    out += ("| # | Repository | Findings | high | medium | info | Not judgeable | Verdict |\n"
            "|---|---|---|---|---|---|---|---|\n")
    for n, r in enumerate(shown):
        sev = r.get("findings_by_severity") or {}
        out += "| %d | %s | %d | %d | %d | %d | %d | %s |\n" % (
            n, gh.code(r["name"]), r["total_findings"], sev.get("high", 0), sev.get("medium", 0), sev.get("info", 0),
            r["not_judgeable_count"], gh.code(r["report"]))
    if len(shown) < len(repos):
        out += "\n%d more repositor%s not listed here (all are in org.json).\n" % (
            len(repos) - len(shown), "y is" if len(repos) - len(shown) == 1 else "ies are")
    return out


def _list(title, items, fmt, cap):
    out = "\n### %s (%d)\n\n" % (title, len(items))
    if not items:
        return out + "None.\n"
    shown = items if cap is None else items[:cap]
    for x in shown:
        out += "- %s\n" % fmt(x)
    if len(shown) < len(items):
        out += ("\n%d more are not listed here, to stay under GitHub's summary size limit (all are in org.json).\n"
                % (len(items) - len(shown)))
    return out


def _src(x):
    return "entry %d, %s" % (x["input_index"] + 1, gh.md(x["source"]))


def body(doc, list_cap=None):
    out = [headline(doc), totals(doc), worst_table(doc), repo_table(doc)]
    out.append(_list("Failed", doc.get("failed") or [],
                     lambda x: "%s (%s) — %s: %s" % (gh.code(x["name"]), _src(x), gh.code(x["reason"]),
                                                     gh.md(x["detail"])), list_cap))
    out.append(_list("Duplicates (not judged again)", doc.get("duplicates") or [],
                     lambda x: "%s (%s) — the same directory as entry %d %s" % (
                         gh.code(x["name"]), _src(x), x["duplicate_of"] + 1, gh.code(x["duplicate_of_name"])),
                     list_cap))
    out.append(_list("Over the limit (not judged; `max-repos` %s)" % doc["input"].get("max_repos"),
                     doc.get("skipped_over_limit") or [], lambda x: "%s (%s)" % (gh.code(x["name"]), _src(x)),
                     list_cap))
    return "".join(out)


def fitted_body(doc, budget):
    text = body(doc)
    if len(text.encode("utf-8")) <= budget:
        return text
    cap = max(len(doc.get(k) or []) for k in ("failed", "duplicates", "skipped_over_limit"))
    while cap > render.LIST_FLOOR:
        cap = max(render.LIST_FLOOR, cap // 2)
        text = body(doc, list_cap=cap)
        if len(text.encode("utf-8")) <= budget:
            return text
    return text


def band(lic, outs, sel, doc):
    c = (doc or {}).get("counts")
    lines = ["> **Paid tier — `mode: org`**%s.%s\n" % (
        " (as given to the wrapper's entry; no licence step ran)" if lic is None else "",
        "" if c is None else " %d of %d repositor%s judged." % (c["judged"], c["requested"],
                                                                "y" if c["requested"] == 1 else "ies"))]
    lines += render.licence_lines("paid", lic, None, sel)
    if outs.get("org-path"):
        lines.append(">\n> Org scan (`repogrant.org-scan/v1`): %s\n" % gh.code(outs["org-path"]))
        lines.append(">\n> Verdict JSON of row n of the list below (byte-identical to the CLI's output): %s next to "
                     "it.\n" % gh.code(org.REPORTS_DIR + "/<n>.json"))
    lines.append(">\n> `mode: org` writes no SARIF, no JUnit and no annotations of findings.\n")
    return "".join(lines)


def gate_section(sel, doc, code, hit_repos=(), no_verdict=(), not_scanned=0):
    """The scan's wording (render.gate_section), counted in judged repositories; then every repository that hits (the
    list is not cut: at most `max-repos` short lines). no_verdict: org.json's failed entries with reason `no-verdict`,
    and not_scanned: the repositories of a run whose detect step did not finish, when they count against the gate
    (RG A-1)."""
    out = "\n### Gate\n\n"
    if sel.get("input_errors"):
        return out + "Not evaluated: input error (nothing was checked). Exit code %d.\n" % code
    if doc is None and not_scanned:
        return out + ("%s → **fail**: no org scan was produced; the %d repositor%s to judge ha%s no verdict "
                      "(analysis failure), which counts against the gate. Exit code %d.\n"
                      % (gate.describe(sel["gate"]), not_scanned, "y" if not_scanned == 1 else "ies",
                         "s" if not_scanned == 1 else "ve", code))
    if doc is None:
        return out + "No org scan was produced. Exit code %d (`on-error: %s`).\n" % (code, sel.get("on_error", "warn"))
    if sel.get("gate") is None:
        return out + "Not applied (see the notes). Exit code %d.\n" % code
    judged = doc["counts"]["judged"]
    nv = len(no_verdict)
    out += ("%s → **%s**: %d of %d judged repositor%s hit%s the gate (%d finding(s) in all)%s. Exit code %d.\n" % (
        gate.describe(sel["gate"]), "fail" if (hit_repos or nv) else "pass", len(hit_repos), judged,
        "y" if judged == 1 else "ies", "s" if len(hit_repos) == 1 else "",
        sum(h["hits"] for h in hit_repos),
        "" if not nv else "; %d repositor%s with no verdict count%s against it (analysis failure)"
        % (nv, "y" if nv == 1 else "ies", "s" if nv == 1 else ""), code))
    for h in hit_repos:
        out += "- %s (row %d, %s): %d of %d finding(s) hit the gate\n" % (
            gh.code(h["name"]), h["row"], gh.code("%s/%d.json" % (org.REPORTS_DIR, h["row"])), h["hits"],
            h["findings"])
    for f in no_verdict:
        out += "- %s (%s): no verdict, counted as a hit\n" % (gh.code(f["name"]), _src(f))   # as the Failed list
    c = doc["counts"]
    if nv and (c["failed"] - nv or c["duplicates"] or c["skipped_over_limit"]):
        out += ("\nThe other entries that were not judged (failed %d, duplicates %d, over the limit %d) are not "
                "counted by the gate.\n" % (c["failed"] - nv, c["duplicates"], c["skipped_over_limit"]))
    elif not nv and (c["failed"] or c["duplicates"] or c["skipped_over_limit"]):
        out += ("\nEntries that were not judged (failed %d, duplicates %d, over the limit %d) are not counted by the "
                "gate.\n" % (c["failed"], c["duplicates"], c["skipped_over_limit"]))
    return out


def emit(doc, sel, errors, outs, code, lic=None, hit_repos=(), no_verdict=(), not_scanned=0):
    render.licence_annotations("paid", lic, sel)
    for x in sel.get("warnings") or []:
        gh.warning(x, title="RepoGrant input")
    for x in sel.get("input_errors") or []:
        gh.warning(x, title="RepoGrant input error")
    for e in errors:
        gh.warning("internal error in %s: %s" % (e.get("step"), e.get("message")), title="RepoGrant")
    head = "## RepoGrant org scan — %s\n\n" % gh.md(sel.get("name") or "")
    head += band(lic, outs, sel, doc)
    head += gate_section(sel, doc, code, hit_repos, no_verdict, not_scanned)
    head += render.notes(sel, errors)
    if doc is None:
        text = head + "\nNo org scan was produced in this run.\n"
    else:
        text = head + "\n" + fitted_body(doc, render.SUMMARY_LIMIT - len(head.encode("utf-8")) - 1)
    gh.append_summary(text)
