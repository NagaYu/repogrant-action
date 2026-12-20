"""Build 4 tests (BUSINESS-PHASE2-4.md): T-6 — the semantic diff (`mode: diff`, paid): the base / head checks (§4.2),
the cell classes and the order table (§4.3), the finding pairing (§4.4), diff.json, the summary, the annotations,
SARIF baselineState (§4.5), the diff gate and its exit codes (§4.6), and I-1 / I-3 for the diff.

  python3.12 -m unittest discover -s action/tests -v
"""
import ast
import json
import os
import re
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
PROJECT = os.path.dirname(ACTION)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import harness  # noqa: E402
import licence_harness as H  # noqa: E402
import run_local  # noqa: E402
import test_build1 as B1  # noqa: E402
import test_build2 as B2  # noqa: E402
import trees  # noqa: E402
from wrapper import detect, diff, diff_render, gate, identity, sarif, selection  # noqa: E402

PY = B1.PY
NAME = B1.NAME
VENDOR = B1.VENDOR
DESIGN = os.path.join(PROJECT, "BUSINESS-PHASE1-DESIGN.md")
GIT = {".git/HEAD": "ref: refs/heads/main\n"}
DIFF_IN = {"mode": "diff", "base-path": "base", "head-path": "head"}


def tearDownModule():
    B1.tearDownModule()
    H.cleanup()


def T(spec):
    return dict(GIT, **spec)


# Synthetic base / head pairs (T-6's end condition: widen, narrow, make not-judgeable, add a surface, .git file,
# nesting). All content written for these tests.
EMPTY = T({"README.md": "nothing\n"})
CODEX_NEVER = T({".codex/config.toml": 'approval_policy = "never"\n'})
CODEX_WW = T({".codex/config.toml": 'sandbox_mode = "workspace-write"\n'})
CODEX_RO = T({".codex/config.toml": 'sandbox_mode = "read-only"\n'})
GEMINI_SANDBOX = T({".gemini/settings.json": json.dumps({"tools": {"sandbox": False}})})
GEMINI_EMPTY = T({".gemini/settings.json": "{}"})
CLAUDE_NPM = T({".claude/settings.json": json.dumps({"permissions": {"allow": ["Bash(npm test)"]}})})
CLAUDE_BAD = T({".claude/settings.json": "{ not json"})


def ws_pair(base, head, base_dir="base", head_dir="head", plant=True):
    ws = B1.tmp("rg-ws-diff-")
    if base is not None:
        trees.write(os.path.join(ws, *base_dir.split("/")), base, plant=plant)
    if head is not None:
        trees.write(os.path.join(ws, *head_dir.split("/")), head, plant=plant)
    return ws


def paid(ws, inputs=None, **kw):
    inp = dict(DIFF_IN)
    inp.update(inputs or {})
    return harness.run(PY, ws, "paid", NAME, inputs=inp, **kw)


def rc(res):
    return res["steps"]["render"]["rc"]


def read(p, mode="r"):
    return B2.read(p, mode)


def ddoc(res):
    return json.loads(read(res["outputs"]["diff-path"]))


def verdict_bytes(spec):
    d = B1.tmp("rg-v-")
    trees.write(d, spec, plant=False)
    out = os.path.join(B1.tmp("rg-vo-"), "v.json")
    ok, msg = detect.run(VENDOR, d, NAME, out)
    assert ok, msg
    return read(out, "rb")


def ops(res):
    return [a for a in res["annotations"] if not a["props"].get("title", "").startswith("RepoGrant escalation")]


def esc_anns(res):
    return [a for a in res["annotations"] if a["props"].get("title", "").startswith("RepoGrant escalation")]


def cell(level, consent=None, source="config"):
    return {"level": level, "consent_required": consent, "source": source}


# ------------------------------------------------------------------------------------------------ §4.3 classes
class OrderTable(unittest.TestCase):
    def test_table_is_the_designs(self):
        """ORDER is §4.3's table as written in the design (parsed from BUSINESS-PHASE1-DESIGN.md)."""
        if not os.path.isfile(DESIGN):
            self.skipTest(B1.NEEDS_DESIGN)
        with open(DESIGN, encoding="utf-8") as fh:
            text = fh.read()
        sec = text[text.index("### 4.3"):text.index("### 4.4")]
        got = {}
        for line in sec.splitlines():
            m = re.match(r"^\| (\w+) \| (.+?) \| (.+?) \|$", line)
            if not m or m.group(1) not in diff.DIMENSION_ORDER:
                continue
            groups, cur = [], []
            for tok in re.findall(r"`[^`]+`|<|=|/", m.group(2)):
                if tok == "<":
                    groups.append(tuple(cur))
                    cur = []
                elif tok.startswith("`"):
                    cur.append(tok.strip("`"))
            groups.append(tuple(cur))
            got[m.group(1)] = tuple(groups)
        # the design writes "`workspace / consent-required`" as one backticked value
        self.assertEqual(got, diff.ORDER)

    def test_detector_vocabulary_is_in_the_table_or_unordered(self):
        sys.path.insert(0, VENDOR)
        try:
            from repogrant.defaults import DEFAULTS
        finally:
            sys.path.remove(VENDOR)
        vocab = {c["value"] for d in DEFAULTS.values() for c in d.values() if c.get("judgeable")}
        with open(os.path.join(VENDOR, "repogrant", "authority.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())

        def consts(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return {node.value}
            if isinstance(node, ast.IfExp):
                return consts(node.body) | consts(node.orelse)
            return set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "AuthorityCell" and len(n.args) > 1:
                vocab |= consts(n.args[1])
            if isinstance(n, ast.Assign) and any((isinstance(t, ast.Attribute) and t.attr == "level") or
                                                 (isinstance(t, ast.Name) and t.id == "lvl") for t in n.targets):
                vocab |= consts(n.value)
            if (isinstance(n, ast.Tuple) and len(n.elts) >= 2 and isinstance(n.elts[0], ast.Constant)
                    and isinstance(n.elts[0].value, str) and isinstance(n.elts[1], ast.Constant)
                    and n.elts[1].value in (True, False, None)):
                vocab |= {n.elts[0].value}
        known = {v for groups in diff.ORDER.values() for g in groups for v in g}
        unordered = {"depends-on-vcs", "firewall+recommended-allowlist (platform-side)", "sandbox-configured"}
        self.assertGreaterEqual(len(vocab), 15)
        self.assertEqual(vocab - known - unordered, set())

    def test_every_ordered_pair(self):
        n = 0
        for dim, groups in diff.ORDER.items():
            for i, gi in enumerate(groups):
                for j, gj in enumerate(groups):
                    for a in gi:
                        for b in gj:
                            if a == b:
                                continue
                            cls, basis = diff.classify(dim, cell(a, False), cell(b, False))
                            want = "escalation" if j > i else "reduction" if j < i else "changed-unordered"
                            self.assertEqual(cls, want, (dim, a, b))
                            n += 1
        self.assertGreater(n, 40)

    def test_not_judgeable_is_never_escalation_or_reduction(self):
        for dim, groups in diff.ORDER.items():
            for g in groups:
                for v in g:
                    self.assertEqual(diff.classify(dim, cell(v), cell("not-judgeable", None, "not-judgeable"))[0],
                                     "judgeability-lost")
                    self.assertEqual(diff.classify(dim, cell("not-judgeable", None, "not-judgeable"), cell(v))[0],
                                     "judgeability-gained")
        self.assertIsNone(diff.classify("secret_reach", cell("not-judgeable", None, "not-judgeable"),
                                        cell("not-judgeable", None, "not-judgeable"))[0])

    def test_consent_and_source_and_unordered(self):
        c = diff.classify
        self.assertEqual(c("filesystem_write", cell("workspace", True), cell("workspace", False)),
                         ("escalation", "consent"))
        self.assertEqual(c("filesystem_write", cell("workspace", False), cell("workspace", True)),
                         ("reduction", "consent"))
        self.assertEqual(c("network_egress", cell("on", None), cell("on", False))[0], "changed-unordered")
        self.assertEqual(c("network_egress", cell("on", None, "default"), cell("on", None, "config")),
                         ("source-only", "source"))
        self.assertEqual(c("network_egress", cell("on", None), cell("on", None)), (None, None))
        self.assertEqual(c("filesystem_write", cell("depends-on-vcs", True), cell("unrestricted", False))[0],
                         "changed-unordered")
        self.assertEqual(c("network_egress", cell("off"), cell("sandbox-configured"))[0], "changed-unordered")
        self.assertEqual(c("auto_approval", cell("present-trust-gated", True), cell("present-runmode-gated", True)),
                         ("changed-unordered", "different levels of equal rank"))
        self.assertEqual(c("command_execution", cell("future-word"), cell("unrestricted"))[0], "changed-unordered")
        self.assertEqual(c("new_dimension", cell("a"), cell("b"))[0], "changed-unordered")
        self.assertEqual(c("command_execution", None, cell("blocked"))[0], "changed-unordered")
        # level dominates consent
        self.assertEqual(c("command_execution", cell("consent-required", False), cell("unrestricted", True))[0],
                         "escalation")


# ------------------------------------------------------------------------------------------------ §4.4 findings
def finding(check="R2", tool="claude_code", dim="command_execution", sev="medium", title="t", ev=(("f", "l"),),
            detail="d", excerpt="x", tools=None):
    f = {"check": check, "class": "c-" + check, "severity": sev, "title": title, "detail": detail,
         "evidence": [{"file": a, "locator": b, "excerpt": excerpt} for a, b in ev]}
    if tool:
        f["tool"] = tool
    if tools:
        f["tools"] = tools
    if dim:
        f["dimension"] = dim
    return f


class Findings(unittest.TestCase):
    def cmp(self, b, h):
        return diff.compare_findings({"findings": b}, {"findings": h})

    def test_detail_and_excerpt_are_not_compared(self):
        r = self.cmp([finding()], [finding(detail="other words", excerpt="other excerpt")])
        self.assertEqual((r["added"], r["removed"], r["changed"], r["unchanged_count"]), ([], [], [], 1))

    def test_each_compared_field(self):
        for kw, field in (({"sev": "high"}, "severity"), ({"title": "u"}, "title"),
                          ({"ev": (("f", "l"), ("g", "m"))}, "evidence"), ({"ev": (("f", "other"),)}, "evidence")):
            r = self.cmp([finding()], [finding(**kw)])
            self.assertEqual([c["differences"] for c in r["changed"]], [[field]], kw)
        r = self.cmp([finding(check="R3", tool=None, tools=["a", "b"])],
                     [finding(check="R3", tool=None, tools=["a", "c"])])
        self.assertEqual(r["changed"][0]["differences"], ["tools"])

    def test_severity_up_and_down(self):
        up = self.cmp([finding(sev="info")], [finding(sev="high")])["changed"][0]
        down = self.cmp([finding(sev="high")], [finding(sev="medium")])["changed"][0]
        self.assertEqual((up["severity_up"], up["severity_down"]), (True, False))
        self.assertEqual((down["severity_up"], down["severity_down"]), (False, True))

    def test_duplicate_keys_pair_in_verdict_order(self):
        b = [finding(title="a"), finding(title="b")]
        h = [finding(title="a"), finding(title="c"), finding(title="d")]
        r = self.cmp(b, h)
        self.assertEqual([c["head"]["title"] for c in r["changed"]], ["c"])
        self.assertEqual([c["base"]["title"] for c in r["changed"]], ["b"])
        self.assertEqual([f["title"] for f in r["added"]], ["d"])
        self.assertEqual(r["unchanged_count"], 1)
        self.assertEqual(identity.occurrences(h), [0, 1, 2])

    def test_key_is_identity_key(self):
        r = self.cmp([finding(dim="filesystem_read")], [finding(dim="filesystem_write")])
        self.assertEqual((len(r["added"]), len(r["removed"]), len(r["changed"])), (1, 1, 0))


# ------------------------------------------------------------------------------------------------ diff.json
class DiffDocument(unittest.TestCase):
    def test_pure_and_byte_stable(self):
        b, h = verdict_bytes(EMPTY), verdict_bytes(trees.DEMO)
        one = diff.dumps(diff.build(b, h))
        self.assertEqual(one, diff.dumps(diff.build(b, h)))
        self.assertEqual(one, diff.dumps(json.loads(one)))       # sorted keys, indent 2, final newline
        self.assertTrue(one.endswith("}\n"))
        d = json.loads(one)
        self.assertEqual(d["schema"], "repogrant.diff/v1")
        self.assertEqual(d["base"]["report_sha256"], __import__("hashlib").sha256(b).hexdigest())
        for k in ("counts", "counts_by_tool", "escalations", "reductions", "judgeability_lost", "judgeability_gained",
                  "changed_unordered", "source_only_count", "analysis_failed", "findings", "not_judgeable",
                  "parse_problems", "surfaces", "context_changes", "summary"):
            self.assertIn(k, d)
        self.assertEqual(sorted(d["counts_by_tool"]), sorted(diff.TOOL_ORDER))
        self.assertEqual(sum(d["counts"].values()), sum(len(d[n]) for n in diff.LISTED.values())
                         + d["source_only_count"])
        cells = [(c["tool"], c["dimension"]) for n in diff.LISTED.values() for c in d[n]]
        order = [(t, x) for t in diff.TOOL_ORDER for x in diff.DIMENSION_ORDER]
        for n in diff.LISTED.values():
            got = [(c["tool"], c["dimension"]) for c in d[n]]
            self.assertEqual(got, sorted(got, key=order.index))
        self.assertEqual(len(cells), len(set(cells)))

    def test_same_tree_is_empty(self):
        b = verdict_bytes(trees.DEMO)
        d = diff.build(b, b)
        self.assertEqual(sum(d["counts"].values()), 0)
        self.assertEqual(d["summary"]["findings_unchanged"], len(json.loads(b)["findings"]))
        self.assertEqual((d["findings"]["added"], d["findings"]["removed"], d["findings"]["changed"]), ([], [], []))

    def test_synthetic_pairs(self):
        cases = [
            (EMPTY, CODEX_NEVER, {"escalation": 1}, {}),
            (CODEX_WW, CODEX_RO, {"reduction": 2}, {}),
            (EMPTY, CODEX_WW, {"escalation": 2, "source-only": 1}, {}),
            (GEMINI_SANDBOX, GEMINI_EMPTY, {"judgeability-lost": 1}, {}),
            (GEMINI_EMPTY, GEMINI_SANDBOX, {"judgeability-gained": 1}, {}),
            (CLAUDE_NPM, CLAUDE_BAD, {"reduction": 1}, {"parse_problems_added": 1}),
            (EMPTY, GEMINI_EMPTY, {}, {"surfaces_added": 1}),
        ]
        for b, h, want, extra in cases:
            d = diff.build(verdict_bytes(b), verdict_bytes(h))
            self.assertEqual({k: v for k, v in d["counts"].items() if v}, want, (b, h))
            if "parse_problems_added" in extra:
                self.assertEqual(d["summary"]["parse_problems_added"], 1)
                self.assertEqual(d["not_judgeable"]["added"][0]["kind"], "parse-problem")
            if "surfaces_added" in extra:
                self.assertEqual([(s["tool"], s["file"]) for s in d["surfaces"]["added"]],
                                 [("gemini_cli", ".gemini/settings.json")])
        d = diff.build(verdict_bytes(EMPTY), verdict_bytes(CODEX_WW))
        self.assertEqual([(c["dimension"], c["basis"]) for c in d["escalations"]],
                         [("command_execution", "level"), ("filesystem_write", "consent")])

    def test_one_side_missing(self):
        h = verdict_bytes(trees.DEMO)
        d = diff.build(None, h)
        self.assertEqual((d["compared"], d["analysis_failed"], d["base"]), (False, {"base": True, "head": False}, None))
        self.assertEqual(d["summary"]["analysis_failure"], "base")
        d = diff.build(h, None)
        self.assertEqual((d["compared"], d["analysis_failed"]), (False, {"base": False, "head": True}))
        self.assertEqual(d["summary"]["analysis_failure"], "head")
        self.assertEqual(sum(d["counts"].values()), 0)
        self.assertIsNone(diff.build(h, h)["summary"]["analysis_failure"])
        with self.assertRaises(ValueError):
            diff.build(None, None)
        with self.assertRaises(ValueError):
            diff.build(b'{"report_version": "2.0"}', h)

    def test_no_clock_network_or_licence_in_diff_modules(self):
        bad = {"time", "datetime", "random", "socket", "ssl", "http", "urllib.request", "threading", "uuid"}
        for mod in ("diff.py", "diff_render.py"):
            with open(os.path.join(ACTION, "wrapper", mod), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            names = set()
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    names |= {a.name for a in n.names}
                elif isinstance(n, ast.ImportFrom):
                    names |= {n.module or ""} | {a.name for a in n.names}
            self.assertEqual(names & bad, set(), mod)
            self.assertNotIn("licence", names, mod)


# ------------------------------------------------------------------------------------------------ the gate
class DiffGate(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(gate.diff_settings("", "", "")[0],
                         {"kind": "diff", "fail_on": ["escalation"], "fail_on_severity": "medium",
                          "severity_given": False, "judgeability_loss": True})
        self.assertEqual(gate.diff_settings("New-Findings, escalation", "high", "FALSE")[0]["fail_on"],
                         ["escalation", "new-findings"])
        self.assertEqual(gate.diff_settings("none", "", "false")[0]["fail_on"], "none")
        for bad in ("any", "R3", "none,escalation", "escalations"):
            self.assertEqual(gate.diff_settings(bad, "", "")[0], None, bad)
        self.assertEqual(gate.diff_settings("", "", "yes")[0], None)
        self.assertEqual(gate.diff_settings("", "low", "")[0], None)
        # the diff values are not scan values
        self.assertEqual(gate.settings("escalation", "")[0], None)

    def test_hits(self):
        doc = {"analysis_failed": {"base": False, "head": True},
               "summary": {"escalation_count": 2, "judgeability_lost_count": 1, "parse_problems_added": 3,
                           "analysis_failure": "head"},
               "findings": {"added": [finding(sev="high"), finding(sev="medium"), finding(sev="info"),
                                      finding(sev="not-judgeable")]}}
        h = lambda fo, sev="", jl="": gate.diff_hits(doc, gate.diff_settings(fo, sev, jl)[0])["total"]  # noqa
        self.assertEqual(h(""), 2 + 1 + 3 + 1)
        self.assertEqual(h("", jl="false"), 2)
        # RG A-1 (2026-12-20): the head's analysis failure now counts with new-findings too (before: 2, 1, 3)
        self.assertEqual(h("new-findings"), 2 + 1)
        self.assertEqual(h("new-findings", "high"), 1 + 1)
        self.assertEqual(h("new-findings", "info"), 3 + 1)
        self.assertEqual(h("new-findings", jl="false"), 2)
        self.assertEqual(h("escalation,new-findings", jl="false"), 4)
        self.assertEqual(h("none"), 0)
        self.assertEqual(gate.diff_hits(None, gate.diff_settings("", "", "")[0])["total"], 0)

    def test_failed_side_counts_alike(self):  # RG BR-26: J-56 changed by the owner (base = head = both)
        def doc(side):
            return {"analysis_failed": {"base": side == "base", "head": side == "head"},
                    "summary": {"escalation_count": 0, "judgeability_lost_count": 0, "parse_problems_added": 0,
                                "analysis_failure": side},
                    "findings": {"added": []}}
        cases = [(doc("base"), ()), (doc("head"), ()), (None, ("base", "head"))]
        for d, nv in cases:
            h = lambda fo, jl="": gate.diff_hits(d, gate.diff_settings(fo, "", jl)[0], nv)  # noqa: E731
            self.assertEqual((h("")["analysis_failure"], h("")["total"]), (1, 1), (d, nv))
            self.assertEqual(h("", "false")["total"], 0, (d, nv))
            self.assertEqual(h("none")["total"], 0, (d, nv))
            self.assertEqual(h("new-findings")["total"], 1, (d, nv))    # RG A-1 (2026-12-20); before: 0
            self.assertEqual(h("new-findings", "false")["total"], 0, (d, nv))
            self.assertEqual(h("escalation,new-findings")["total"], 1, (d, nv))
        self.assertEqual(gate.failed_sides(None, ("head", "base")), ("base", "head"))
        self.assertEqual(gate.failed_sides(doc(None)), ())


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class DiffRuns(unittest.TestCase):
    """The T-6 end condition: synthetic base / head pairs through the wrapper's steps; class and exit code as in the
    tables (BUSINESS-PHASE2-4.md §3)."""

    def check(self, base, head, inputs, code, gate_out, counts=None):
        res = paid(ws_pair(base, head), inputs)
        self.assertEqual(rc(res), code, (inputs, res["summary"][:1500]))
        self.assertEqual({k: v["rc"] for k, v in res["steps"].items() if k != "render"},
                         {"init": 0, "select": 0, "detect": 0, "cleanup": 0})
        self.assertEqual(res["outputs"]["gate"], gate_out)
        if counts is not None:
            self.assertEqual({k: v for k, v in ddoc(res)["counts"].items() if v}, counts)
        return res

    def test_widen(self):
        res = self.check(EMPTY, CODEX_NEVER, {}, 1, "fail", {"escalation": 1})
        self.assertEqual(res["outputs"]["escalation-count"], "1")
        anns = esc_anns(res)
        self.assertEqual([(a["level"], a["props"].get("file")) for a in anns], [("error", "head/.codex/config.toml")])
        self.assertIn("`consent-required` (consent yes (per call), source default) → `unrestricted` (consent no, "
                      "source config)", res["summary"])
        self.check(EMPTY, CODEX_NEVER, {"fail-on": "none"}, 0, "pass")
        # the head also adds one R3 finding (high): new-findings fails on it, and escalations are then warnings
        res = self.check(EMPTY, CODEX_NEVER, {"fail-on": "new-findings", "fail-on-severity": "info"}, 1, "fail")
        self.assertIn("1 finding(s) added", res["summary"])
        self.assertEqual([a["level"] for a in esc_anns(res)], ["warning"])

    def test_narrow(self):
        res = self.check(CODEX_WW, CODEX_RO, {}, 0, "pass", {"reduction": 2})
        self.assertEqual((res["outputs"]["escalation-count"], esc_anns(res)), ("0", []))
        self.assertIn("### Reductions (2)", res["summary"])

    def test_make_not_judgeable(self):
        res = self.check(GEMINI_SANDBOX, GEMINI_EMPTY, {}, 1, "fail", {"judgeability-lost": 1})
        self.assertEqual(res["outputs"]["escalation-count"], "0")   # judgeability-lost is counted by the gate only
        self.assertEqual(esc_anns(res), [])                         # annotations: escalations only
        self.check(GEMINI_SANDBOX, GEMINI_EMPTY, {"fail-on-judgeability-loss": "false"}, 0, "pass")
        self.check(GEMINI_EMPTY, GEMINI_SANDBOX, {}, 0, "pass", {"judgeability-gained": 1})

    def test_parse_problem_added(self):
        res = self.check(CLAUDE_NPM, CLAUDE_BAD, {}, 1, "fail", {"reduction": 1})
        self.assertIn("1 parse problem(s) added", res["summary"])
        self.check(CLAUDE_NPM, CLAUDE_BAD, {"fail-on-judgeability-loss": "false"}, 0, "pass")
        # repairing the file to an allow-list widens command execution against the defaults
        self.check(CLAUDE_BAD, CLAUDE_NPM, {}, 1, "fail", {"escalation": 1})

    def test_add_surface(self):
        res = self.check(EMPTY, GEMINI_EMPTY, {}, 0, "pass", {})
        self.assertEqual(len(ddoc(res)["surfaces"]["added"]), 1)
        self.assertIn("### Surfaces added (1)", res["summary"])

    def test_new_findings(self):
        n_added = len(diff.build(verdict_bytes(EMPTY), verdict_bytes(trees.DEMO))["findings"]["added"])
        res = self.check(EMPTY, trees.DEMO, {"fail-on": "new-findings"}, 1, "fail")
        self.assertEqual(ddoc(res)["summary"]["findings_added"], n_added)
        self.check(EMPTY, trees.DEMO, {"fail-on": "escalation, new-findings", "fail-on-severity": "high"}, 1, "fail")
        # nothing added: same tree on both sides
        self.check(trees.DEMO, trees.DEMO, {"fail-on": "escalation,new-findings", "fail-on-severity": "info"}, 0,
                   "pass", {})
        self.check(trees.DEMO, CODEX_RO, {"fail-on": "new-findings"}, 0, "pass")

    def test_annotations_are_escalations_only(self):
        res = self.check(EMPTY, trees.DEMO, {}, 1, "fail")
        d = ddoc(res)
        anns = esc_anns(res)
        self.assertEqual(len(anns), d["summary"]["escalation_count"])
        self.assertTrue(all(a["level"] == "error" for a in anns))
        self.assertEqual([a for a in res["annotations"] if a["props"].get("title", "").startswith("RepoGrant R")], [])
        self.assertTrue(all(a["level"] == "warning" for a in ops(res)))

    def test_summary_shape(self):
        res = self.check(CODEX_WW, trees.DEMO, {}, 1, "fail")
        s, d = res["summary"], ddoc(res)
        self.assertIn("### Cell changes (tool × dimension)", s)
        self.assertIn("| **All** |", s)
        self.assertEqual(s.count("\n%d. **" % d["summary"]["escalation_count"]) >= 1, True)
        self.assertIn("Source only (level and consent unchanged): %d." % d["source_only_count"], s)
        self.assertIn("### Findings removed", s)

    def test_detector_runs_twice_with_the_same_name(self):
        res = paid(ws_pair(EMPTY, trees.DEMO), {"keep-reports": "true"})
        h = json.loads(read(res["outputs"]["report-path"]))
        b = json.loads(read(os.path.join(os.path.dirname(res["outputs"]["report-path"]), "report-base.json")))
        self.assertEqual((b["target"], h["target"]), (NAME, NAME))
        self.assertEqual(trees.imported_markers(res["runner_temp"]), [])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class DiffInputErrors(unittest.TestCase):
    """§4.2 / R-10 and the build-4 prompt: these are paid input errors (exit 2, nothing checked)."""

    def assert_input_error(self, ws, inputs, needle):
        res = harness.run(PY, ws, "paid", NAME, inputs=inputs)
        self.assertEqual(rc(res), 2, res["summary"][:800])
        self.assertEqual(res["outputs"]["gate"], "error")
        self.assertEqual(res["outputs"]["diff-path"], "")
        self.assertNotIn("report-base.json", res["work_snapshot"])
        self.assertNotIn("report-head.json", res["work_snapshot"])
        msgs = " ".join(a["message"] for a in res["annotations"])
        self.assertIn(needle, msgs)
        self.assertIn("nothing was checked", msgs)
        return res

    def test_worktree_git_file(self):
        ws = ws_pair(EMPTY, None)
        trees.write(os.path.join(ws, "head"), {".git": "gitdir: ../base/.git/worktrees/head\n", "a": "x\n"})
        self.assert_input_error(ws, DIFF_IN, "has a `.git` that is not a directory")

    def test_no_git(self):
        ws = ws_pair(EMPTY, {"README.md": "x\n"})
        self.assert_input_error(ws, DIFF_IN, "`head-path` 'head' has no `.git` directory")

    def test_nested(self):
        ws = ws_pair(EMPTY, EMPTY, base_dir="head/base")
        self.assert_input_error(ws, dict(DIFF_IN, **{"base-path": "head/base"}), "`base-path` is inside `head-path`")
        self.assert_input_error(ws, dict(DIFF_IN, **{"base-path": "head", "head-path": "head/base"}),
                                "`head-path` is inside `base-path`")
        self.assert_input_error(ws, dict(DIFF_IN, **{"base-path": "head", "head-path": "./head/"}),
                                "are the same directory")
        ws2 = B1.workspace(EMPTY)
        trees.write(os.path.join(ws2, "head"), EMPTY)
        self.assert_input_error(ws2, dict(DIFF_IN, **{"base-path": "."}), "`head-path` is inside `base-path`")

    def test_outside_and_absolute_and_symlink(self):
        ws = ws_pair(EMPTY, EMPTY)
        outside = B1.tmp("rg-outside-")
        trees.write(outside, EMPTY)
        self.assert_input_error(ws, dict(DIFF_IN, **{"head-path": os.path.relpath(outside, ws)}),
                                "is outside the workspace")
        self.assert_input_error(ws, dict(DIFF_IN, **{"head-path": os.path.join(ws, "head")}),
                                "must be relative to the workspace")
        os.symlink(outside, os.path.join(ws, "link"))
        self.assert_input_error(ws, dict(DIFF_IN, **{"head-path": "link"}), "is outside the workspace")

    def test_missing_and_not_a_directory(self):
        ws = ws_pair(EMPTY, EMPTY)
        self.assert_input_error(ws, {"mode": "diff", "head-path": "head"}, "`base-path` is required")
        self.assert_input_error(ws, dict(DIFF_IN, **{"head-path": "nope"}), "is not a directory")
        self.assert_input_error(ws, dict(DIFF_IN, **{"head-path": "head/README.md"}), "is not a directory")

    def test_bad_gate_values(self):
        ws = ws_pair(EMPTY, EMPTY)
        self.assert_input_error(ws, dict(DIFF_IN, **{"fail-on": "any"}), "is not valid with `mode: diff`")
        self.assert_input_error(ws, dict(DIFF_IN, **{"fail-on-judgeability-loss": "maybe"}), "not one of true, false")
        self.assert_input_error(ws, dict(DIFF_IN, **{"keep-reports": "1"}), "`keep-reports` '1'")
        self.assert_input_error(ws, dict(DIFF_IN, **{"fail-on-severity": "low"}), "`fail-on-severity`")
        # and in scan, the diff values are input errors
        res = harness.run(PY, B1.workspace(EMPTY), "paid", NAME, inputs={"fail-on": "escalation"})
        self.assertEqual(rc(res), 2)

    def test_symlink_inside_workspace_is_followed(self):
        ws = ws_pair(EMPTY, CODEX_NEVER, head_dir="real-head")
        os.symlink(os.path.join(ws, "real-head"), os.path.join(ws, "head"))
        res = paid(ws)
        self.assertEqual((rc(res), ddoc(res)["summary"]["escalation_count"]), (1, 1))
        self.assertEqual(esc_anns(res)[0]["props"]["file"], "real-head/.codex/config.toml")


# ------------------------------------------------------------------------------------------------ side failures
def drop(side):
    def hook(step, work):
        if step == "select":
            sel = json.loads(read(os.path.join(work, "selection.json")))
            for t in sel["trees"]:
                if t["side"] in side:
                    shutil.rmtree(t["tree"])
    return hook


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class SideFailures(unittest.TestCase):
    """A side whose detector run fails (its tree removed between select and detect: the detector exits 2)."""

    def test_head_fails(self):
        res = paid(ws_pair(EMPTY, trees.DEMO), after_step=drop("head"))
        d = ddoc(res)
        self.assertEqual((d["compared"], d["analysis_failed"]), (False, {"base": False, "head": True}))
        self.assertEqual((rc(res), res["outputs"]["gate"], res["outputs"]["sarif-path"]), (1, "fail", ""))
        self.assertIn("head analysis failure", res["summary"])
        self.assertTrue(any("internal error in detect: head: detector exited with 2" in a["message"]
                            for a in res["annotations"]))
        res = paid(ws_pair(EMPTY, trees.DEMO), {"fail-on-judgeability-loss": "false"}, after_step=drop("head"))
        self.assertEqual((rc(res), res["outputs"]["gate"]), (0, "pass"))
        res = paid(ws_pair(EMPTY, trees.DEMO), {"on-error": "fail", "fail-on": "none"}, after_step=drop("head"))
        self.assertEqual(rc(res), 2)

    def test_base_fails(self):
        # RG BR-26 (J-56 changed by the owner, 2026-11-28): counted exactly like a head failure
        res = paid(ws_pair(EMPTY, trees.DEMO), after_step=drop("base"))
        d = ddoc(res)
        self.assertEqual((d["compared"], d["analysis_failed"]), (False, {"base": True, "head": False}))
        self.assertEqual(d["summary"]["analysis_failure"], "base")
        self.assertEqual((rc(res), res["outputs"]["gate"]), (1, "fail"))
        self.assertIn("base analysis failure (not compared)", res["summary"])
        self.assertIn("Not compared: the base tree has no verdict", res["summary"])
        self.assertTrue(any("internal error in detect: base: detector exited with 2" in a["message"]
                            for a in res["annotations"]))
        s = json.loads(read(res["outputs"]["sarif-path"]))
        self.assertEqual(s["runs"][0]["properties"]["diff"], {"compared": False})
        self.assertTrue(all("baselineState" not in r for r in s["runs"][0]["results"]))
        self.assertEqual(res["outputs"]["finding-count"], str(len(s["runs"][0]["results"])))
        res = paid(ws_pair(EMPTY, trees.DEMO), {"fail-on-judgeability-loss": "false"}, after_step=drop("base"))
        self.assertEqual((rc(res), res["outputs"]["gate"]), (0, "pass"))
        self.assertEqual(rc(paid(ws_pair(EMPTY, trees.DEMO), {"fail-on": "none"}, after_step=drop("base"))), 0)
        self.assertEqual(rc(paid(ws_pair(EMPTY, trees.DEMO), {"on-error": "fail"}, after_step=drop("base"))), 2)
        self.assertEqual(rc(paid(ws_pair(EMPTY, trees.DEMO), {"on-error": "fail", "fail-on-judgeability-loss": "false"},
                                 after_step=drop("base"))), 2)

    def test_failure_matrix_is_symmetric(self):
        """base, head and both: the same exit code under each setting (RG BR-26)."""
        settings = (({}, 1), ({"fail-on-judgeability-loss": "false"}, 0), ({"on-error": "fail"}, 2),
                    ({"fail-on": "none"}, 0), ({"fail-on": "new-findings"}, 1),   # RG A-1 (2026-12-20); before: 0
                    ({"fail-on": "new-findings", "fail-on-judgeability-loss": "false"}, 0))
        for side in (("base",), ("head",), ("base", "head")):
            for inputs, want in settings:
                res = paid(ws_pair(EMPTY, trees.DEMO), inputs, after_step=drop(side))
                self.assertEqual(rc(res), want, (side, inputs))

    def test_both_fail_no_files_and_stale_removed(self):
        ws = ws_pair(EMPTY, trees.DEMO)
        out = os.path.join(ws, "out")
        first = paid(ws, {"out-dir": "out", "keep-reports": "true"})
        self.assertEqual(sorted(os.listdir(out)), sorted(["diff.json", "repogrant.sarif", "report-base.json",
                                                          "report-head.json"]))
        res = paid(ws, {"out-dir": "out"}, after_step=drop(("base", "head")))
        # RG BR-26: counted like a one-sided failure (exit 1 by default); no files, and `gate` stays `error`
        self.assertEqual((rc(res), res["outputs"]["gate"], res["outputs"]["diff-path"]), (1, "error", ""))
        self.assertEqual(os.listdir(out), [])
        self.assertIn("No diff was produced in this run.", res["summary"])
        self.assertIn("analysis failure on both sides (not compared)", res["summary"])
        self.assertEqual(first["outputs"]["gate"], "fail")
        for inputs, want in (({"fail-on-judgeability-loss": "false"}, 0), ({"on-error": "fail"}, 2)):
            ws = ws_pair(EMPTY, trees.DEMO)   # a fresh pair: drop() removed the trees above
            out = os.path.join(ws, "out")
            self.assertEqual(paid(ws, {"out-dir": "out"})["outputs"]["gate"], "fail")
            res = paid(ws, dict(inputs, **{"out-dir": "out"}), after_step=drop(("base", "head")))
            self.assertEqual((rc(res), res["outputs"]["gate"], os.listdir(out)), (want, "error", []), inputs)
            self.assertFalse(any(a["props"].get("title") == "RepoGrant input error" for a in res["annotations"]),
                             inputs)


# ------------------------------------------------------------------------------------------------ outputs, I-1, I-3
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Outputs(unittest.TestCase):
    def test_keep_reports_bytes_equal_cli(self):  # I-1
        ws = ws_pair(EMPTY, trees.DEMO)
        res = paid(ws, {"keep-reports": "true"})
        head = res["outputs"]["report-path"]
        base = os.path.join(os.path.dirname(head), "report-base.json")
        ref = B2.ref_dir()
        if ref is None:
            self.skipTest(B1.NEEDS_EXPORT)
        self.assertEqual(read(head, "rb"), harness.cli(PY, ref, os.path.join(ws, "head"), NAME)[1])
        self.assertEqual(read(base, "rb"), harness.cli(PY, ref, os.path.join(ws, "base"), NAME)[1])
        # diff.json is the diff of exactly those bytes
        self.assertEqual(read(res["outputs"]["diff-path"]), diff.dumps(diff.build(read(base, "rb"),
                                                                                  read(head, "rb"))))

    def test_without_keep_reports(self):
        ws = ws_pair(EMPTY, trees.DEMO)
        paid(ws, {"keep-reports": "true", "out-dir": "o"})
        res = paid(ws, {"out-dir": "o"})
        self.assertEqual(sorted(os.listdir(os.path.join(ws, "o"))), ["diff.json", "repogrant.sarif"])
        self.assertEqual((res["outputs"]["report-path"], res["outputs"]["junit-path"]), ("", ""))
        self.assertEqual(set(res["outputs"]), {"report-path", "sarif-path", "diff-path", "junit-path", "finding-count",
                                               "escalation-count", "gate"})

    def test_sarif_baseline_state_and_schema(self):
        res = paid(ws_pair(CODEX_WW, trees.DEMO))
        doc = json.loads(read(res["outputs"]["sarif-path"]))
        B2.validator().validate(doc)
        results = doc["runs"][0]["results"]
        fps = [r["partialFingerprints"][sarif.FINGERPRINT_KEY] for r in results]
        self.assertEqual(len(fps), len(set(fps)))
        d = ddoc(res)
        n_head = len(results) - doc["runs"][0]["properties"]["diff"]["absent_results"]
        self.assertEqual(n_head, d["summary"]["findings_added"] + d["summary"]["findings_changed"]
                         + d["summary"]["findings_unchanged"])
        states = [r["baselineState"] for r in results]
        self.assertEqual(states.count("absent"), d["summary"]["findings_removed"]
                         + sum(1 for c in d["findings"]["changed"] if c["severity_down"]))
        self.assertTrue(all(r["properties"]["side"] == "base" for r in results if r["baselineState"] == "absent"))
        for r in results:
            if r["baselineState"] == "absent" and r.get("locations"):
                self.assertTrue(r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"].startswith("base/"))

    def test_sarif_mapping(self):
        b = {"report_version": "1.0", "findings": [finding(title="same"), finding(dim="filesystem_read", sev="info"),
                                                   finding(dim="network_egress", sev="high"),
                                                   finding(dim="secret_reach", title="old"),
                                                   finding(dim="auto_approval")]}
        h = {"report_version": "1.0", "findings": [finding(title="same"), finding(dim="filesystem_read", sev="high"),
                                                   finding(dim="network_egress", sev="medium"),
                                                   finding(dim="secret_reach", title="new"),
                                                   finding(dim="filesystem_write")]}
        doc = sarif.build_diff(h, "head", None, b, "base", None)
        got = [(r["properties"].get("dimension"), r["baselineState"], r["properties"]["diff"])
               for r in doc["runs"][0]["results"]]
        self.assertEqual(got, [("command_execution", "unchanged", "unchanged"),
                               ("filesystem_read", "new", "changed (severity up)"),
                               ("network_egress", "updated", "changed (severity down)"),
                               ("secret_reach", "updated", "changed"),
                               ("filesystem_write", "new", "added"),
                               ("network_egress", "absent", "changed (severity down): base side"),
                               ("auto_approval", "absent", "removed")])
        B2.validator().validate(doc)
        # the head part equals the scan SARIF's results apart from baselineState and properties.diff
        scan = sarif.build(h, "head")["runs"][0]["results"]
        for r, s in zip(doc["runs"][0]["results"], scan):
            r = json.loads(json.dumps(r))
            del r["baselineState"], r["properties"]["diff"]
            self.assertEqual(r, s)

    def test_i3_diff_and_sarif_bytes_do_not_depend_on_key_time_or_gate(self):
        ws = ws_pair(CODEX_WW, trees.DEMO)
        variants = [({}, False, {}), ({"fail-on": "none"}, True, {"TZ": "Pacific/Kiritimati"}),
                    ({"fail-on": "new-findings", "fail-on-severity": "info"}, True, {"LANG": "C", "LC_ALL": "C"}),
                    ({"fail-on-judgeability-loss": "false", "keep-reports": "true"}, False, {"TZ": "America/Adak"})]
        diffs, sarifs = set(), set()
        for inp, key, env in variants:
            res = paid(ws, inp, licence_key_given=key, extra_env=env)
            diffs.add(read(res["outputs"]["diff-path"], "rb"))
            sarifs.add(read(res["outputs"]["sarif-path"], "rb"))
        self.assertEqual((len(diffs), len(sarifs)), (1, 1))
        text = diffs.pop().decode("utf-8")
        for needle in (ws, os.path.realpath(ws), "licence", "PAID_", "FREE_", harness.DUMMY_KEY):
            self.assertNotIn(needle, text)


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class DiffThroughActionYml(unittest.TestCase):
    """action.yml with the licence steps (fake Polar on 127.0.0.1): the diff bytes do not depend on the licence
    state (whose expiry dates are relative to the clock), and the key is verified once per run."""

    def test_licence_states_and_one_verification(self):
        ws = ws_pair(CODEX_WW, trees.DEMO)
        srv = H.server()
        seen, diffs, sarifs = set(), set(), set()
        # requests per run: one verification (row 2: from the cache, none; row 9: one verification, retried up to the
        # R-3 limit of 3 requests)
        expect = {"paid-diff-a": 1, "row2": 0, "row5-valid-grace": 1, "row9-transient": 3, "notice": 1}
        for name in expect:
            args = H.scenario(name)
            n0 = srv.count(args["licence_key"])
            rep = run_local.run(ws, PY, dict(DIFF_IN), extra_env={"TZ": "Asia/Tokyo" if "row" in name else "UTC"},
                                **args)
            self.assertEqual(srv.count(args["licence_key"]) - n0, expect[name], name)
            seen.add(rep["outputs"]["licence-state"])
            self.assertEqual(rep["exit_code"], 1, name)
            self.assertEqual(rep["outputs"]["gate"], "fail")
            diffs.add(read(rep["outputs"]["diff-path"], "rb"))
            sarifs.add(read(rep["outputs"]["sarif-path"], "rb"))
        self.assertEqual(seen, {"PAID_VERIFIED", "PAID_CACHED", "PAID_EXPIRY_GRACE", "PAID_UNVERIFIED"})
        self.assertEqual((len(diffs), len(sarifs)), (1, 1))

    def test_free_diff_is_unchanged(self):
        ws = ws_pair(EMPTY, trees.DEMO)
        rep = run_local.run(ws, PY, dict(DIFF_IN, **{"keep-reports": "true", "fail-on": "escalation"}))
        self.assertEqual(rep["exit_code"], 0)
        self.assertEqual({k: v for k, v in rep["outputs"].items() if v}, {"licence-state": "FREE_NO_KEY"})
        msgs = " ".join(a["message"] for a in rep["annotations"])
        for needle in ("`mode: diff` needs a paid licence; the free tier ran `scan` of the working tree",
                       "`base-path` is ignored in the free tier", "`keep-reports` is ignored in the free tier",
                       "`fail-on` is ignored in the free tier"):
            self.assertIn(needle, msgs)


# ------------------------------------------------------------------------------------------------ render units
class RenderUnits(unittest.TestCase):
    def synthetic(self, n):
        c = {"tool": "claude_code", "dimension": "command_execution", "class": "escalation", "basis": "level",
             "base": cell("blocked"), "head": cell("unrestricted", False), "base_evidence": [],
             "head_evidence": [{"file": "<docs>", "locator": "<default>"}, {"file": "x.json", "locator": "a"}],
             "head_rationale": "why"}
        return {"escalations": [dict(c) for _ in range(n)], "tool_labels": {"claude_code": "Claude Code"}}

    def test_annotation_cap_50(self):
        anns, rest = diff_render.annotations(self.synthetic(60), gate.diff_settings("", "", "")[0], "head")
        self.assertEqual((len(anns), rest), (50, 10))
        self.assertEqual(anns[0][2]["file"], "head/x.json")
        anns, _ = diff_render.annotations(self.synthetic(2), gate.diff_settings("none", "", "")[0], "")
        self.assertEqual([a[0] for a in anns], ["warning", "warning"])
        self.assertEqual(anns[0][2]["file"], "x.json")

    def test_reductions_are_examples_only(self):
        d = diff.build(verdict_bytes(trees.DEMO), verdict_bytes(EMPTY))
        text = diff_render.body(d)
        self.assertGreater(d["summary"]["reduction_count"], diff_render.EXAMPLES)
        sec = text[text.index("### Reductions"):text.index("### Judgeability gained")]
        self.assertEqual(sec.count("\n- "), diff_render.EXAMPLES)
        self.assertIn("Examples (3 of %d" % d["summary"]["reduction_count"], sec)

    def test_summary_fits_the_limit(self):
        big = [finding(title="t%05d" % i, detail="d" * 400) for i in range(4000)]
        b = {"report_version": "1.0", "tools": {}, "findings": []}
        h = {"report_version": "1.0", "tools": {}, "findings": big}
        d = diff.build(json.dumps(b).encode(), json.dumps(h).encode())
        text = diff_render.fitted_body(d, 200_000)
        self.assertLessEqual(len(text.encode("utf-8")), 200_000)
        self.assertIn("more are not listed here", text)
        self.assertIn("### Findings added (4000)", text)


if __name__ == "__main__":
    unittest.main()
