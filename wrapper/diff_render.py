"""Step ④ render for `mode: diff` (paid; BUSINESS-PHASE1-DESIGN.md §4.5; build 4, T-6).

Summary, in this order (as the scan's, wrapper/render.py):
  1. header and tier band  - licence-derived text (render.licence_lines), the output paths
  2. gate                  - the diff gate's settings and what counted (wrapper/gate.py)
  3. notes                 - warnings, input errors, internal errors
  4. body                  - a pure function of the diff document (and the tool labels in it):
       a one-line headline; the counts table (always: classes x tools); every escalation, every judgeability-lost
       cell and every changed-unordered cell itemised; reductions and judgeability-gained as a count and at most
       EXAMPLES examples; source-only as a count only; findings added and changed itemised, removed as a count and
       examples; parse problems added itemised; surfaces added / removed; context changes.
     Over the size limit the itemised lists are cut (halving, never below render.LIST_FLOOR); counts stay complete.
Annotations: escalations only (paid limit ANNOTATION_LIMIT), in the diff's cell order; `error` when the gate counts
escalations, `warning` otherwise. Placed on the first in-tree evidence file of the head cell (head-path prefixed);
none when the head cell's evidence is `<docs>` only.
"""
from . import diff, gate, gh, render

ANNOTATION_LIMIT = 50     # paid diff (build-4 prompt; no source)
EXAMPLES = 3              # reductions, judgeability-gained, findings removed (wrapper constant, no source)
CLASS_HEAD = (("escalation", "Escalation"), ("reduction", "Reduction"), ("judgeability-lost", "Judgeability lost"),
              ("judgeability-gained", "Judgeability gained"), ("changed-unordered", "Changed, not ordered"),
              ("source-only", "Source only"))


def _val(v):
    if v is None:
        return "(absent)"
    return "`%s` (consent %s, source %s)" % (gh.md(v.get("level")), render._consent(v.get("consent_required")),
                                              gh.md(v.get("source")))


def _label(doc, t):
    return (doc.get("tool_labels") or {}).get(t) or t


def change_text(c):
    b, h = c.get("base"), c.get("head")
    if b and h and b.get("level") == h.get("level"):
        if b.get("consent_required") == h.get("consent_required"):
            return "`%s`: source %s → %s" % (gh.md(h.get("level")), gh.md(b.get("source")), gh.md(h.get("source")))
        return "`%s`: consent %s → %s" % (gh.md(h.get("level")), render._consent(b.get("consent_required")),
                                         render._consent(h.get("consent_required")))
    return "%s → %s" % (_val(b), _val(h))


def cell_line(doc, c):
    return "**%s** · %s · %s" % (gh.md(_label(doc, c["tool"])), gh.code(c["dimension"]), change_text(c))


def headline(doc):
    s = doc["summary"]
    if not doc.get("compared"):
        side = "head" if doc["analysis_failed"]["head"] else "base"
        return "**Not compared: the %s tree has no verdict (its analysis failed).**" % side
    parts = []
    esc = doc.get("escalations") or []
    if esc:
        c = esc[0]
        first = "This change escalates %s %s (%s)" % (gh.md(_label(doc, c["tool"])), gh.code(c["dimension"]),
                                                      change_text(c))
        parts.append(first + ("; %d more escalation(s)" % (len(esc) - 1) if len(esc) > 1 else ""))
    else:
        parts.append("No escalation")
    parts.append("judgeability lost %d" % s["judgeability_lost_count"])
    parts.append("findings +%d / −%d / changed %d" % (s["findings_added"], s["findings_removed"],
                                                     s["findings_changed"]))
    return "**" + "; ".join(parts) + ".**"


def counts_table(doc):
    tools = diff._ordered(set(doc.get("counts_by_tool") or {}), diff.TOOL_ORDER)   # JSON objects lose the order
    out = "| Tool | " + " | ".join(h for _c, h in CLASS_HEAD) + " |\n|---|" + "---|" * len(CLASS_HEAD) + "\n"
    for t in tools:
        row = doc["counts_by_tool"][t]
        out += "| %s | %s |\n" % (gh.md(_label(doc, t)), " | ".join(str(row.get(c, 0)) for c, _h in CLASS_HEAD))
    out += "| **All** | %s |\n" % " | ".join("**%d**" % doc["counts"].get(c, 0) for c, _h in CLASS_HEAD)
    return out


def _ev(evs):
    return "; ".join("%s · %s" % (gh.md(e.get("file", "")), gh.md(e.get("locator", ""))) for e in evs or [])


def _finding_line(f):
    line = "**%s** · %s · %s · %s · %s" % (gh.md(f.get("check")), gh.md(f.get("severity")), gh.md(f.get("class")),
                                          gh.md(render._finding_tools(f)), gh.md(f.get("title")))
    if f.get("dimension"):
        line += " (%s)" % gh.code(f["dimension"])
    return line


def _items(title, items, fmt, cap, detail=None):
    out = "\n### %s (%d)\n\n" % (title, len(items))
    if not items:
        return out + "None.\n"
    shown = items if cap is None else items[:cap]
    for i, x in enumerate(shown, 1):
        out += "%d. %s\n" % (i, fmt(x))
        if detail:
            d = detail(x)
            if d:
                out += "   - %s\n" % d
    if len(shown) < len(items):
        out += "\n%d more are not listed here (all are in diff.json).\n" % (len(items) - len(shown))
    return out


def _examples(title, items, fmt):
    out = "\n### %s (%d)\n\n" % (title, len(items))
    if not items:
        return out + "None.\n"
    out += "Examples (%d of %d; all are in diff.json):\n\n" % (min(EXAMPLES, len(items)), len(items))
    for x in items[:EXAMPLES]:
        out += "- %s\n" % fmt(x)
    return out


def body(doc, compact=False, list_cap=None):
    out = [headline(doc) + "\n\n"]
    for side in ("base", "head"):
        h = doc.get(side)
        if h is None:
            out.append("- %s: **no verdict** (the detector did not produce one; see the notes)\n" % side)
        else:
            out.append("- %s: verdict %s, sha256 %s, version-controlled root: %s\n" % (
                side, gh.md(h.get("report_version")), gh.code((h.get("report_sha256") or "")[:16] + "…"),
                "yes" if h.get("version_controlled") else "no"))
    if compact:
        out.append("\n_The summary was shortened to stay under GitHub's size limit: evidence is omitted%s._\n"
                   % ("" if list_cap is None else ", and lists are cut to %d entries" % list_cap))
    if not doc.get("compared"):
        return "".join(out)
    for c in doc.get("context_changes") or []:
        out.append("\nContext change: %s %s → %s (not counted as an authority change).\n"
                   % (gh.code(c.get("kind")), gh.md(c.get("base")), gh.md(c.get("head"))))
    out.append("\n### Cell changes (tool × dimension)\n\n" + counts_table(doc))
    ev = None if compact else (lambda c: ("head evidence: " + _ev(c.get("head_evidence")))
                               if c.get("head_evidence") else None)
    line = lambda c: cell_line(doc, c)  # noqa: E731
    out.append(_items("Escalations", doc.get("escalations") or [], line, list_cap, ev))
    out.append(_items("Judgeability lost", doc.get("judgeability_lost") or [], line, list_cap, ev))
    out.append(_items("Changed, not ordered", doc.get("changed_unordered") or [], line, list_cap, ev))
    out.append(_examples("Reductions", doc.get("reductions") or [], line))
    out.append(_examples("Judgeability gained", doc.get("judgeability_gained") or [], line))
    out.append("\nSource only (level and consent unchanged): %d.\n" % doc.get("source_only_count", 0))
    fd = doc.get("findings") or {}
    fev = None if compact else (lambda f: ("evidence: " + _ev(f.get("evidence"))) if f.get("evidence") else None)
    out.append(_items("Findings added", fd.get("added") or [], _finding_line, list_cap, fev))
    out.append(_items("Findings changed", fd.get("changed") or [],
                      lambda c: "%s — %s%s" % (_finding_line(c["head"]), ", ".join(c["differences"]),
                                              " (severity up)" if c.get("severity_up") else
                                              " (severity down)" if c.get("severity_down") else ""), list_cap))
    out.append(_examples("Findings removed", fd.get("removed") or [], _finding_line))
    pp = doc.get("parse_problems") or {}
    out.append(_items("Parse problems added", pp.get("added") or [],
                      lambda p: "%s · %s — %s" % (gh.md(_label(doc, p.get("tool"))), gh.md(p.get("file")),
                                                 gh.md(p.get("reason"))), list_cap))
    out.append("\nParse problems removed: %d.\n" % len(pp.get("removed") or []))
    sf = doc.get("surfaces") or {}
    fmt_s = lambda s: "%s · %s (%s)" % (gh.md(_label(doc, s.get("tool"))), gh.md(s.get("file")),  # noqa: E731
                                        gh.md(s.get("kind")))
    out.append(_items("Surfaces added", sf.get("added") or [], fmt_s, list_cap))
    out.append(_items("Surfaces removed", sf.get("removed") or [], fmt_s, list_cap))
    return "".join(out)


def fitted_body(doc, budget):
    text = body(doc)
    if len(text.encode("utf-8")) <= budget:
        return text
    text = body(doc, compact=True)
    if len(text.encode("utf-8")) <= budget:
        return text
    fd = doc.get("findings") or {}
    cap = max([len(doc.get(k) or []) for k in ("escalations", "judgeability_lost", "changed_unordered")]
              + [len(fd.get(k) or []) for k in ("added", "changed")]
              + [len((doc.get(k) or {}).get(s) or []) for k in ("parse_problems", "surfaces")
                 for s in ("added", "removed")])
    while cap > render.LIST_FLOOR:
        cap = max(render.LIST_FLOOR, cap // 2)
        text = body(doc, compact=True, list_cap=cap)
        if len(text.encode("utf-8")) <= budget:
            return text
    return text


def annotation_location(c, head_rel):
    for e in c.get("head_evidence") or []:
        p = e.get("file") or ""
        if p and not p.startswith("<"):
            return (head_rel + "/" + p) if head_rel else p
    return None


def annotations(doc, settings, head_rel):
    esc = (doc or {}).get("escalations") or []
    chosen = esc[:ANNOTATION_LIMIT]
    lvl = "error" if gate.escalation_is_gated(settings) else "warning"
    out = []
    for c in chosen:
        b, h = c.get("base") or {}, c.get("head") or {}
        msg = "%s %s: %s → %s" % (_label(doc, c["tool"]), c["dimension"], b.get("level"), h.get("level"))
        if c.get("basis") == "consent":
            msg += " (consent required: %s → %s)" % (b.get("consent_required"), h.get("consent_required"))
        msg += " [escalation]"
        if c.get("head_rationale"):
            msg += " — " + c["head_rationale"]
        out.append((lvl, msg, {"title": "RepoGrant escalation (%s · %s)" % (c["tool"], c["dimension"]),
                               "file": annotation_location(c, head_rel)}))
    return out, len(esc) - len(chosen)


def gate_section(sel, doc, hits, code):
    out = "\n### Gate\n\n"
    s = sel.get("gate")
    if sel.get("input_errors"):
        return out + "Not evaluated: input error (nothing was checked). Exit code %d.\n" % code
    lead = "No verdict on either side: not compared. " if doc is None else ""
    if s is None:
        return out + lead + "Not applied. Exit code %d.\n" % code
    sides = ("base", "head") if doc is None else gate.failed_sides(doc)
    failure = {("base",): "base analysis failure", ("head",): "head analysis failure",
               ("base", "head"): "analysis failure on both sides"}.get(tuple(sides), "analysis failure")
    parts = []
    for k, what in (("escalation", "escalation(s)"), ("judgeability_lost", "judgeability-lost cell(s)"),
                    ("parse_problems_added", "parse problem(s) added"),
                    ("analysis_failure", failure + " (not compared)"), ("new_findings", "finding(s) added")):
        if hits.get(k):
            parts.append(("%d %s" % (hits[k], what)) if k != "analysis_failure" else what)
    return out + lead + "%s → **%s**%s. Exit code %d.\n" % (
        gate.describe_diff(s), "fail" if hits["total"] else "pass", (": " + ", ".join(parts)) if parts else "",
        code) + ("" if code != 2 else "\n`on-error: fail` and an internal error was recorded, so the exit code is 2.\n")


OUT_LINES = (("diff-path", "Diff (`repogrant.diff/v1`)"), ("sarif-path", "SARIF 2.1.0 of the head, with baselineState"),
             ("report-path", "Head verdict JSON (byte-identical to the CLI's output)"),
             ("base-report-path", "Base verdict JSON (byte-identical to the CLI's output)"))


def band(lic, outs, sel, n_annotated, n_not_annotated):
    lines = ["> **Paid tier — `mode: diff`**%s. Base %s, head %s.\n" % (
        " (as given to the wrapper's entry; no licence step ran)" if lic is None else "",
        _tree(sel, "base"), _tree(sel, "head"))]
    lines += render.licence_lines("paid", lic, None, sel)
    for key, what in OUT_LINES:
        if outs.get(key):
            lines.append(">\n> %s: %s\n" % (what, gh.code(outs[key])))
    if n_annotated or n_not_annotated:
        lines.append("\n%d escalation(s) annotated%s.\n" % (
            n_annotated, "" if not n_not_annotated else "; %d more are not (limit %d), all are listed below"
            % (n_not_annotated, ANNOTATION_LIMIT)))
    return "".join(lines)


def _tree(sel, side):
    for t in sel.get("trees") or []:
        if t["side"] == side:
            return gh.code(t["rel"] or ".")
    return "—"


def emit(doc, sel, errors, outs, hits, code, lic=None):
    render.licence_annotations("paid", lic, sel)
    for x in sel.get("warnings") or []:
        gh.warning(x, title="RepoGrant input")
    for x in sel.get("input_errors") or []:
        gh.warning(x, title="RepoGrant input error")
    for e in errors:
        gh.warning("internal error in %s: %s" % (e.get("step"), e.get("message")), title="RepoGrant")
    head_rel = next((t["rel"] for t in sel.get("trees") or [] if t["side"] == "head"), "")
    anns, rest = ([], 0) if doc is None else annotations(doc, sel.get("gate"), head_rel)
    for level, msg, props in anns:
        gh.command(level, msg, **props)
    head = "## RepoGrant diff — %s\n\n" % gh.md(((doc or {}).get("head") or (doc or {}).get("base") or {}).get(
        "target") or sel.get("name") or "")
    head += band(lic, outs, sel, len(anns), rest)
    head += gate_section(sel, doc, hits, code)
    head += render.notes(sel, errors)
    if doc is None:
        text = head + "\nNo diff was produced in this run.\n"
    else:
        text = head + "\n" + fitted_body(doc, render.SUMMARY_LIMIT - len(head.encode("utf-8")) - 1)
    gh.append_summary(text)
    return len(anns)
