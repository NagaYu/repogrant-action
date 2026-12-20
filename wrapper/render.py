"""Step ④ render (BUSINESS-PHASE1-DESIGN.md §3.2; build 1: summary and annotations of a scan; `mode: diff` is
wrapper/diff_render.py).

The summary has three parts, written in this order:
  1. header and tier band   - the only part that depends on the tier and the licence state (licence.json; I-3:
                              licence-derived text kept apart). Build 3: the free tier's reason, the paid state,
                              expiry, grace, fail-open and the 30-day notice (FlagParity's banner texts).
  2. notes                  - warnings about the inputs and internal errors (from select / detect / init)
  3. body                   - a pure function of the verdict JSON: per-tool table of the 6 dimensions, the
                              findings, the not-judgeable list. Identical for free and paid (tests check it).
Annotations: one per finding, in the verdict's `findings` order (the detector's sort_key). Free: the first 10, all
`warning`. Paid: all of them; `error` for the findings that hit the gate, `warning` for the others (§3.2, T-3).
Operational warnings (notes) are separate annotations and do not count towards the 10 (J-11).
"""
import re

from . import gate, gh, licence_state

SUMMARY_LIMIT = 1_000_000          # bytes; GitHub's step-summary limit is 1 MiB (J-12)
FREE_ANNOTATION_LIMIT = 10          # R-5
LIST_FLOOR = 20                     # when even the compact body is too large, lists are cut to fit, never below this
_DOC_URL = re.compile(r"^https://[A-Za-z0-9._~/#?=&%:+-]+$")
FREE_REASON = {"FREE_NO_KEY": "no licence key was given (`licence-key` is empty)",
               "FREE_INVALID": "the licence key was not found, was revoked or was disabled",
               "FREE_EXPIRED": "the licence has expired"}
PAID_FEATURES = ("SARIF 2.1.0 and JUnit XML", "the semantic diff of base and head (`mode: diff`)",
                 "the organisation-wide scan (`mode: org`)", "the gate (`fail-on`)")


def _consent(v):
    return {True: "yes (per call)", False: "no"}.get(v, "n/a")


def _evidence_line(e):
    f, loc = e.get("file", ""), e.get("locator", "")
    s = "%s · %s" % (gh.md(f), gh.md(loc))
    if e.get("excerpt"):
        s += " — “%s”" % gh.md(e["excerpt"])
    url = e.get("url", "")
    if url:
        s += " — " + ("[source](%s)" % url if _DOC_URL.match(url) else gh.md(url))
    return s


def _finding_tools(f):
    if f.get("tool"):
        return f["tool"]
    return ", ".join(f.get("tools") or []) or "—"


def body(report, compact=False, list_cap=None):
    """The tier-independent part of the summary. `compact` drops details and evidence (file and locator stay); `list_cap` cuts
    the findings and not-judgeable lists to that many entries (the counts stay complete)."""
    out = []
    s = report.get("summary", {})
    facts = report.get("repo_facts", {})
    out.append("Verdict report_version %s from repogrant %s. Version-controlled root: **%s**. Secret-bearing "
               "paths: %d.\n" % (gh.md(report.get("report_version")), gh.md(report.get("tool_version")),
                                 "yes" if facts.get("version_controlled") else "no",
                                 len(facts.get("secret_paths") or [])))
    by_check = ", ".join("%s %d" % (gh.md(k), v) for k, v in sorted((s.get("findings_by_check") or {}).items()))
    by_sev = ", ".join("%s %d" % (gh.md(k), v) for k, v in sorted((s.get("findings_by_severity") or {}).items()))
    out.append("**Findings: %d**%s%s. **Not judgeable: %d.**\n" % (
        s.get("total_findings", 0), (" (" + by_check + ")") if by_check else "", ("; " + by_sev) if by_sev else "",
        s.get("not_judgeable_count", 0)))
    if compact:
        out.append("_The summary was shortened to stay under GitHub's size limit: details and evidence "
                   "are omitted%s._\n" % ("" if list_cap is None else ", and lists are cut to %d entries" % list_cap))

    out.append("\n### Authority per tool\n")
    for key, t in (report.get("tools") or {}).items():
        out.append("\n#### %s (%s)\n\n" % (gh.md(t.get("label", key)), gh.code(key)))
        out.append("| Dimension | Level | Consent required | Source |\n|---|---|---|---|\n")
        for c in t.get("authority") or []:
            out.append("| %s | %s | %s | %s |\n" % (gh.md(c.get("dimension")), gh.md(c.get("level")),
                                                    _consent(c.get("consent_required")), gh.md(c.get("source"))))
        surfaces = [x for x in t.get("surfaces") or [] if x.get("present")]
        if surfaces:
            out.append("\nSurfaces read: %s\n" % ", ".join(
                "%s (%s%s)" % (gh.md(x.get("file")), gh.md(x.get("kind")), "" if x.get("parsed") else ", not parsed")
                for x in surfaces))
        probs = t.get("parse_problems") or []
        if probs:
            out.append("\nParse problems: %s\n" % "; ".join(
                "%s — %s" % (gh.md(p.get("file")), gh.md(p.get("reason"))) for p in probs))

    findings = report.get("findings") or []
    shown = findings if list_cap is None else findings[:list_cap]
    out.append("\n### Findings (%d)\n\n" % len(findings))
    if not findings:
        out.append("None.\n")
    for i, f in enumerate(shown, 1):
        line = "%d. **%s** · %s · %s · %s · %s" % (i, gh.md(f.get("check")), gh.md(f.get("severity")),
                                                  gh.md(f.get("class")), gh.md(_finding_tools(f)),
                                                  gh.md(f.get("title")))
        if f.get("dimension"):
            line += " (%s)" % gh.code(f["dimension"])
        out.append(line + "\n")
        if not compact:
            if f.get("detail"):
                out.append("   - %s\n" % gh.md(f["detail"]))
            for e in f.get("evidence") or []:
                out.append("   - evidence: %s\n" % _evidence_line(e))
        else:
            files = sorted({(e.get("file", ""), e.get("locator", "")) for e in f.get("evidence") or []})
            if files:
                out.append("   - at: %s\n" % "; ".join("%s · %s" % (gh.md(a), gh.md(b)) for a, b in files))
    if len(shown) < len(findings):
        out.append("\n%d more finding(s) are not listed here.\n" % (len(findings) - len(shown)))

    nj = report.get("not_judgeable") or []
    shown_nj = nj if list_cap is None else nj[:list_cap]
    out.append("\n### Not judgeable (%d)\n\n" % len(nj))
    if not nj:
        out.append("None.\n")
    else:
        out.append("| Tool | Dimension or file | Reason |\n|---|---|---|\n")
        for x in shown_nj:
            what = x.get("dimension") or x.get("file") or ""
            out.append("| %s | %s | %s |\n" % (gh.md(x.get("tool")), gh.md(what),
                                              gh.md(x.get("reason")) if not compact else gh.md(x.get("kind"))))
        if len(shown_nj) < len(nj):
            out.append("\n%d more not-judgeable item(s) are not listed here.\n" % (len(nj) - len(shown_nj)))
    return "".join(out)


def fitted_body(report, budget):
    text = body(report)
    if len(text.encode("utf-8")) <= budget:
        return text
    text = body(report, compact=True)
    if len(text.encode("utf-8")) <= budget:
        return text
    cap = max(len(report.get("findings") or []), len(report.get("not_judgeable") or []))
    while cap > LIST_FLOOR:
        cap = max(LIST_FLOOR, cap // 2)
        text = body(report, compact=True, list_cap=cap)
        if len(text.encode("utf-8")) <= budget:
            return text
    return text


def annotation_location(f, tree_rel):
    """The first evidence file that is in the tree (not `<docs>`), as a path relative to the workspace."""
    for e in f.get("evidence") or []:
        p = e.get("file") or ""
        if p and not p.startswith("<"):
            return (tree_rel + "/" + p) if tree_rel else p
    return None


def annotations(report, tier, tree_rel, settings=None):
    """settings: the gate settings (paid; None = no gate). The free tier never uses them."""
    findings = report.get("findings") or []
    chosen = findings[:FREE_ANNOTATION_LIMIT] if tier == "free" else findings
    out = []
    for f in chosen:
        lvl = "error" if tier == "paid" and gate.is_hit(f, settings) else "warning"
        msg = f.get("title", "")
        if f.get("detail"):
            msg += " — " + f["detail"]
        msg += " [tool: %s]" % _finding_tools(f)
        out.append((lvl, msg, {"title": "RepoGrant %s (%s)" % (f.get("check"), f.get("severity")),
                                     "file": annotation_location(f, tree_rel)}))
    return out, len(findings) - len(chosen)


def unverified_text(lic):
    if lic.get("unverified_cause") == "action_side":
        return ("the request could not be made or the answer could not be read because of a problem on the "
                "Action's side (not your key)")
    return "the licence service did not answer in time"


def free_reason(lic, fork):
    """The free tier's reason (design §2.4: a pull request from a fork gets no secrets). fork: the head repository of
    a `pull_request` run whose head is another repository, else None."""
    st = lic["state"]
    if st == "FREE_NO_KEY" and fork:
        return ("no licence key reached this run: it is for a pull request from a fork (%s), and GitHub does not "
                "pass secrets to such runs" % gh.code(fork))
    return FREE_REASON.get(st, st)


def lost_and_failing(sel, lic):
    return bool(lic) and sel.get("on_licence_loss") == "fail" and lic["state"] in gate.LOST_STATES


def licence_lines(tier, lic, fork, sel):
    """The licence part of the band (build 3). lic None: no licence step ran (the entry was called directly)."""
    if lic is None:
        return []
    st, exp = lic["state"], lic.get("expires_at")
    if tier == "free":
        out = [">\n> Reason: %s.\n" % free_reason(lic, fork)]
        if st == "FREE_EXPIRED" and exp:
            out.append("> The licence expired on %s and its %d-day grace period has ended. Buy a new licence key and "
                       "replace the secret.\n" % (exp[:10], licence_state.GRACE_DAYS))
        if lost_and_failing(sel, lic):
            out.append(">\n> **The step fails (exit 1): `on-licence-loss: fail` and the licence is no longer "
                       "usable.**\n")
        return out
    facts = "state %s" % gh.code(st)
    if exp:
        facts += ", expires %s" % exp[:10]
    if lic.get("key_hash_prefix"):
        facts += ", key %s" % gh.code(lic["key_hash_prefix"] + "…")
    if st == "PAID_EXPIRY_GRACE":
        out = ["\n> [!WARNING]\n> **The RepoGrant licence has expired — grace period.** Paid features stay on for "
               "the grace period only%s; renew the licence to keep them. (%s)\n"
               % (" (until %s)" % licence_state.grace_end(exp) if exp else "", facts)]
        if lic.get("unverified_cause"):
            out.append("> The licence could not be re-checked on this run: %s.\n" % unverified_text(lic))
        return out
    if st == "PAID_UNVERIFIED":
        out = ["\n> [!WARNING]\n> **RepoGrant could not verify the licence key** and kept the paid features on "
               "(fail-open): %s. (%s)\n" % (unverified_text(lic), facts)]
    else:
        out = [">\n> Licence: %s.\n" % facts]
    nd = lic.get("expiry_notice_days")
    if nd is not None and exp:
        out.append("\n> [!IMPORTANT]\n> **The RepoGrant licence expires on %s** (%s). Licences do not renew "
                   "automatically: buy a new licence key and replace the secret before then.\n"
                   % (exp[:10], "in less than a day" if nd == 0 else "in %d day%s" % (nd, "" if nd == 1 else "s")))
    return out


def band(tier, n_annotated, n_not_annotated, report_present, outs, lic=None, fork=None, sel=None):
    lines = []
    if tier == "free":
        lines.append("> **Free tier.** The whole tree is checked with every class (R1–R6). Output is this summary "
                     "and at most %d annotations; no machine-readable file is written, and the step exits 0 (1 only "
                     "with `on-licence-loss: fail` after a licence was lost).\n>\n"
                     "> A paid licence adds: %s.\n" % (FREE_ANNOTATION_LIMIT, "; ".join(PAID_FEATURES)))
        lines += licence_lines(tier, lic, fork, sel or {})
    else:
        lines.append("> **Paid tier**%s.\n"
                     % (" (as given to the wrapper's entry; no licence step ran)" if lic is None else ""))
        lines += licence_lines(tier, lic, fork, sel or {})
        for key, what in (("report-path", "Verdict JSON (byte-identical to the CLI's output)"),
                          ("sarif-path", "SARIF 2.1.0"), ("junit-path", "JUnit XML")):
            if outs.get(key):
                lines.append(">\n> %s: %s\n" % (what, gh.code(outs[key])))
    if report_present:
        if n_not_annotated:
            lines.append("\n%d of %d finding(s) are annotated (free-tier limit); all are listed below.\n"
                         % (n_annotated, n_annotated + n_not_annotated))
        else:
            lines.append("\nAll %d finding(s) are annotated.\n" % n_annotated)
    return "".join(lines)


def gate_section(tier, sel, report, n_hits, code, analysis_failure=False):
    """Paid only: the gate's settings and result (not licence-derived, but kept out of the tier-independent body).
    analysis_failure: no verdict although the detector was to run on the tree, with the gate applied (RG A-1)."""
    if tier != "paid":
        return ""
    out = "\n### Gate\n\n"
    if sel.get("input_errors"):
        out += "Not evaluated: input error (nothing was checked). Exit code %d.\n" % code
    elif report is None and analysis_failure:
        out += ("%s → **fail**: the tree has no verdict (analysis failure: the tree could not be judged), which "
                "counts against the gate. Exit code %d.\n" % (gate.describe(sel["gate"]), code))
    elif report is None:
        out += "Not evaluated: no verdict. Exit code %d (`on-error: %s`).\n" % (code, sel.get("on_error", "warn"))
    elif sel.get("gate") is None:
        out += "Not applied (see the notes). Exit code %d.\n" % code
    else:
        out += "%s → **%s**: %d of %d finding(s) hit the gate. Exit code %d.\n" % (
            gate.describe(sel["gate"]), "fail" if n_hits else "pass", n_hits,
            len(report.get("findings") or []), code)
    return out


def notes(sel, errors):
    items = []
    for w in sel.get("warnings") or []:
        items.append("warning: " + w)
    for e in sel.get("input_errors") or []:
        items.append("input error: " + e)
    for e in errors:
        items.append("internal error (%s): %s" % (e.get("step"), e.get("message")))
    if not items:
        return ""
    return "\n### Notes\n\n" + "".join("- %s\n" % gh.md(x) for x in items)


def licence_annotations(tier, lic, sel):
    if lic is None:
        return
    st = lic["state"]
    if st in ("FREE_INVALID", "FREE_EXPIRED"):
        gh.warning("RepoGrant ran in the free tier: %s. The gate and the machine-readable outputs are off."
                   % FREE_REASON[st], title="RepoGrant licence")
    elif st == "PAID_EXPIRY_GRACE":
        gh.warning("The RepoGrant licence has expired; paid features are on for the grace period only.",
                   title="RepoGrant licence")
    elif st == "PAID_UNVERIFIED":
        gh.warning("RepoGrant could not verify the licence key (%s); paid features kept on (fail-open)."
                   % unverified_text(lic), title="RepoGrant licence")
    if tier == "free" and lost_and_failing(sel, lic):
        gh.command("error", "RepoGrant: the licence is no longer usable and `on-licence-loss: fail` is set; the step "
                   "fails.", title="RepoGrant licence")


def emit(report, sel, tier, errors, outs, n_hits=0, code=0, lic=None, fork=None, analysis_failure=False):
    """Writes the annotations and the summary. Returns the number of finding annotations written. lic: the
    licence-state document (None when no licence step ran); fork: see free_reason()."""
    target = (report or {}).get("target") or sel.get("name") or ""
    licence_annotations(tier, lic, sel)
    for x in sel.get("warnings") or []:
        gh.warning(x, title="RepoGrant input")
    for x in sel.get("input_errors") or []:
        gh.warning(x, title="RepoGrant input error")
    for e in errors:
        gh.warning("internal error in %s: %s" % (e.get("step"), e.get("message")), title="RepoGrant")
    anns, rest = ([], 0) if report is None else annotations(report, tier, sel.get("tree_rel") or "",
                                                                 sel.get("gate"))
    for level, msg, props in anns:
        gh.command(level, msg, **props)
    head = "## RepoGrant — %s\n\n" % gh.md(target)
    head += band(tier, len(anns), rest, report is not None, outs, lic, fork, sel)
    head += gate_section(tier, sel, report, n_hits, code, analysis_failure)
    head += notes(sel, errors)
    if report is None:
        text = head + "\nNo verdict was produced in this run.\n"
    else:
        budget = SUMMARY_LIMIT - len(head.encode("utf-8")) - 1
        text = head + "\n" + fitted_body(report, budget)
    gh.append_summary(text)
    return len(anns)
