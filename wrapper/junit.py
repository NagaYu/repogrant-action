"""JUnit XML (paid; BUSINESS-PHASE1-DESIGN.md §3.5; T-3).

  testsuites  one per tool, in the verdict's `tools` order, then one `cross-tool` suite for the findings that
              carry no `tool` (R3).
  testcases   one per class x dimension (J-23):
                per-tool suite   R1, R2, R4, R5 x the six dimensions (the order of the tool's `authority` list),
                                 then `R6 · (no dimension)` (R6 findings carry no dimension);
                cross-tool suite R3 x the six dimensions.
              A finding that falls outside this grid (another class without a tool, a class with no dimension)
              gets its own testcase after the grid, in first-seen order. Each `parse-problem` entry of
              `not_judgeable` gets a testcase `parse · <file>` in its tool's suite.
  outcome     findings in the testcase that hit the gate -> <failure> (all of them in its text); findings that do
              not -> <system-out> (with no failure the testcase passes); no finding and the tool x dimension is
              not-judgeable -> <skipped> with the reason; a parse problem -> <skipped> with the reason; otherwise
              the testcase passes.
  counts      every finding is in exactly one testcase; each suite's properties give its `findings`,
              `gated_findings` and `not_judgeable` counts, which add up to the verdict's.
No timestamps, durations or host names: a function of the verdict and the gate settings (I-3).
"""
import re
from xml.etree import ElementTree as ET

from . import gate

FILE_NAME = "junit.xml"
PER_TOOL = ("R1", "R2", "R4", "R5")
CROSS = "cross-tool"
NO_DIM = "(no dimension)"
DIMENSIONS = ("command_execution", "filesystem_read", "filesystem_write", "network_egress", "secret_reach",
              "auto_approval")
_XML_BAD = re.compile("[^\u0009\u000a\u000d -퟿-�\U00010000-\U0010ffff]")


def _x(s):
    return _XML_BAD.sub("�", str(s))


def _finding_text(f):
    lines = ["%s (%s) %s" % (f.get("check"), f.get("severity"), f.get("title", ""))]
    if f.get("detail"):
        lines.append("  " + f["detail"])
    for e in f.get("evidence") or []:
        s = "  evidence: %s · %s" % (e.get("file", ""), e.get("locator", ""))
        if e.get("excerpt"):
            s += " — %s" % e["excerpt"]
        if e.get("url"):
            s += " — %s" % e["url"]
        lines.append(s)
    return "\n".join(lines)


def _dims(report, tool):
    t = (report.get("tools") or {}).get(tool) or {}
    ds = [c.get("dimension") for c in t.get("authority") or [] if c.get("dimension")]
    return ds or list(DIMENSIONS)


def plan(report, settings):
    """[(suite name, label, [case])], case = {"name", "check", "dimension", "findings": [(index, hit)],
    "skip": reason or None}. Exposed for the tests."""
    findings = report.get("findings") or []
    tools = list((report.get("tools") or {}).keys())
    nj_dim = {}
    parse = {}
    for x in report.get("not_judgeable") or []:
        if x.get("kind") == "dimension":
            nj_dim.setdefault((x.get("tool"), x.get("dimension")), x.get("reason", ""))
        else:
            parse.setdefault(x.get("tool"), []).append(x)
    suites, index = [], {}

    def add_case(si, check, dim):
        name = "%s · %s" % (check, dim or NO_DIM)
        case = {"name": name, "check": check, "dimension": dim, "findings": [], "skip": None}
        suites[si][2].append(case)
        index[(si, check, dim)] = case
        return case

    for t in tools:
        suites.append((t, ((report.get("tools") or {}).get(t) or {}).get("label", t), []))
        si = len(suites) - 1
        for c in PER_TOOL:
            for d in _dims(report, t):
                add_case(si, c, d)
        add_case(si, "R6", "")
    suites.append((CROSS, "Cross-tool (R3)", []))
    cross = len(suites) - 1
    for d in DIMENSIONS:
        add_case(cross, "R3", d)
    pos = {s[0]: i for i, s in enumerate(suites)}
    for i, f in enumerate(findings):
        si = pos.get(f.get("tool")) if f.get("tool") else cross
        if si is None:                     # a tool the verdict does not list: own suite
            suites.append((f["tool"], f["tool"], []))
            si = pos[f["tool"]] = len(suites) - 1
        k = (si, f.get("check"), f.get("dimension") or "")
        case = index.get(k) or add_case(si, f.get("check"), f.get("dimension") or "")
        case["findings"].append((i, gate.is_hit(f, settings)))
    for si, (t, _label, cases) in enumerate(suites):
        for case in cases:
            if not case["findings"] and case["dimension"] and (t, case["dimension"]) in nj_dim:
                case["skip"] = "not-judgeable: " + nj_dim[(t, case["dimension"])]
        for x in parse.get(t, []):
            cases.append({"name": "parse · %s" % x.get("file", ""), "check": None, "dimension": None,
                          "findings": [], "skip": "not-judgeable (parse problem): %s" % x.get("reason", "")})
    return suites


def build(report, settings):
    findings = report.get("findings") or []
    nj_by_tool = {}
    for x in report.get("not_judgeable") or []:
        nj_by_tool[x.get("tool")] = nj_by_tool.get(x.get("tool"), 0) + 1
    root = ET.Element("testsuites", {"name": "RepoGrant"})
    tot = {"tests": 0, "failures": 0, "skipped": 0}
    for name, label, cases in plan(report, settings):
        suite = ET.SubElement(root, "testsuite", {"name": _x(name)})
        props = ET.SubElement(suite, "properties")
        n_f = sum(len(c["findings"]) for c in cases)
        n_g = sum(1 for c in cases for _i, h in c["findings"] if h)
        for k, v in (("label", label), ("findings", n_f), ("gated_findings", n_g),
                     ("not_judgeable", nj_by_tool.get(name, 0))):
            ET.SubElement(props, "property", {"name": k, "value": _x(v)})
        cnt = {"tests": 0, "failures": 0, "skipped": 0}
        for c in cases:
            tc = ET.SubElement(suite, "testcase", {"classname": _x("repogrant." + name), "name": _x(c["name"])})
            cnt["tests"] += 1
            hit = [findings[i] for i, h in c["findings"] if h]
            rest = [findings[i] for i, h in c["findings"] if not h]
            if hit:
                e = ET.SubElement(tc, "failure", {
                    "type": "RG-%s" % c["check"],
                    "message": _x("%d finding(s) hit the gate; first: %s" % (len(hit), hit[0].get("title", "")))})
                e.text = _x("\n\n".join(_finding_text(f) for f in hit))
                cnt["failures"] += 1
            elif c["skip"]:
                ET.SubElement(tc, "skipped", {"message": _x(c["skip"])})
                cnt["skipped"] += 1
            if rest:
                so = ET.SubElement(tc, "system-out")
                so.text = _x("%d finding(s) that do not hit the gate:\n\n" % len(rest)
                             + "\n\n".join(_finding_text(f) for f in rest))
        for k in cnt:
            tot[k] += cnt[k]
        suite.set("tests", str(cnt["tests"]))
        suite.set("failures", str(cnt["failures"]))
        suite.set("errors", "0")
        suite.set("skipped", str(cnt["skipped"]))
    for k in ("tests", "failures"):
        root.set(k, str(tot[k]))
    root.set("errors", "0")
    root.set("skipped", str(tot["skipped"]))
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
