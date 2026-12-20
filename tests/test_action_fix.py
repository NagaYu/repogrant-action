"""Action fix tests (ACTION-AUDIT.md A-1 to A-4; owner approval 2026-12-20). Synthetic trees and dummy runs only: no
key, no network (the paid tier is given to the wrapper's entry, as harness.py does).

  A-1  a tree that the paid gate was to judge, on which the detector was run and gave no verdict, counts against the
       gate whenever it is applied (scan: exit 1; org: each `no-verdict` repository, plus an internal error; diff: a
       side with no verdict with every `fail-on` value while `fail-on-judgeability-loss` is true).
  A-2  the detector is not run on a tree in which a path it reads resolves outside the tree; links inside the tree are
       followed as before. SURFACE_FILES / SURFACE_DIRS are checked against what the detector really opens and lists.
  A-3  out-dir and org's reports/ never pass through a link below the workspace; files are never written through a
       link (report.json, *.tmp).
  A-4  a step output value with a line break no longer loses the exit code.

  python3.12 -m unittest discover -s action/tests -p test_action_fix.py -v
"""
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import harness  # noqa: E402
import test_build1 as B1  # noqa: E402
import trees  # noqa: E402
from wrapper import __main__ as M  # noqa: E402
from wrapper import detect, gate  # noqa: E402

PY = B1.PY
NAME = "acme/fix"
VENDOR = B1.VENDOR
GIT = {".git/HEAD": "ref: refs/heads/main\n"}


def tearDownModule():
    B1.tearDownModule()


def hook_tree(extra=""):
    """One Claude Code hook (3 findings, as the audit's tree); extra is JSON text put inside the command string."""
    return dict(GIT, **{".claude/settings.json": '{"hooks":{"PostToolUse":[{"hooks":[{"type":"command",'
                                                 '"command":"echo hi%s"}]}]}}' % extra})


GOOD = hook_tree()
BAD = hook_tree(" \\udcff")        # the audit's A-1 tree: a lone surrogate as a JSON escape (verdict not UTF-8)
CRASH = hook_tree(" \\ud800")      # the detector fails with UnicodeEncodeError


def ws_of(spec_by_dir):
    ws = B1.tmp("rg-fix-ws-")
    for d, spec in spec_by_dir.items():
        trees.write(os.path.join(ws, *d.split("/")) if d else ws, spec, plant=False)
    return ws


def run(ws, tier="paid", **inputs):
    return harness.run(PY, ws, tier, NAME, inputs=inputs)


def rc(res):
    return res["steps"]["render"]["rc"]


def summary_code(res):
    import re
    m = re.findall(r"Exit code (\d)", res["summary"])
    return int(m[0]) if m else None


def errors(res):
    return [a["message"] for a in res["annotations"] if a["message"].startswith("internal error")]


def read(p, mode="r"):
    with open(p, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as fh:
        return fh.read()


# ------------------------------------------------------------------------------------------------------------ A-1
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class A1NoVerdictCountsAgainstTheGate(unittest.TestCase):
    def test_scan(self):
        for spec in (BAD, CRASH):
            ws = ws_of({"": spec})
            for on_error, want in (("", 1), ("warn", 1), ("fail", 2)):
                res = run(ws, **{"fail-on": "any", "on-error": on_error})
                self.assertEqual((rc(res), summary_code(res), res["outputs"]["gate"]), (want, want, "error"),
                                 on_error)
                self.assertIn("the tree has no verdict (analysis failure", res["summary"])
                self.assertEqual(res["outputs"]["report-path"], "")
            # report only: no gate, so nothing counts (an internal error with `on-error: fail` still gives 2)
            self.assertEqual(rc(run(ws)), 0)
            self.assertEqual(rc(run(ws, **{"on-error": "fail"})), 2)
            # the free tier has no gate
            res = run(ws, "free", **{"fail-on": "any"})
            self.assertEqual((rc(res), B1.finding_anns(res)), (0, []))
            self.assertIn("No verdict was produced in this run.", res["summary"])
        # the same tree without the escape: unchanged
        res = run(ws_of({"": GOOD}), **{"fail-on": "any"})
        self.assertEqual((rc(res), res["outputs"]["gate"], res["outputs"]["finding-count"]), (1, "fail", "3"))

    def test_bundle_failure_before_the_detector_is_still_on_error(self):
        """A failure on the Action's side before the detector runs (`init`) is not an analysis failure
        (test_build2.test_internal_error_and_on_error keeps its codes 0 / 0 / 2)."""
        sel = {"tree": "/x", "input_errors": [], "gate": gate.settings("any", "")[0], "on_error": "warn"}
        self.assertTrue(gate.counts_analysis_failure(sel["gate"]))
        self.assertFalse(gate.counts_analysis_failure(gate.settings("none", "")[0]))
        self.assertFalse(gate.counts_analysis_failure(None))

    def test_org(self):
        ws = ws_of({"r1": GOOD, "r2": BAD})
        for on_error, want in (("warn", 1), ("fail", 2)):
            res = run(ws, mode="org", repos="r2", **{"fail-on": "any", "on-error": on_error})
            self.assertEqual((rc(res), summary_code(res), res["outputs"]["gate"], res["outputs"]["repo-count"]),
                             (want, want, "fail", "0"), on_error)
            self.assertIn("1 repository with no verdict counts against it (analysis failure)", res["summary"])
            self.assertIn("- `r2` (entry 1, repos): no verdict, counted as a hit", res["summary"])
            self.assertIn("internal error in render: 1 repository gave no verdict (listed under Failed, reason "
                          "`no-verdict`)", errors(res))
            doc = json.loads(read(res["outputs"]["org-path"]))
            self.assertEqual((doc["counts"]["judged"], [f["reason"] for f in doc["failed"]]), (0, ["no-verdict"]))
        # r1 clean and hitting, r2 without a verdict: both named
        res = run(ws, mode="org", repos="r1\nr2", **{"fail-on": "any"})
        self.assertEqual((rc(res), res["outputs"]["gate"]), (1, "fail"))
        self.assertIn("1 of 1 judged repository hits the gate (3 finding(s) in all); 1 repository with no verdict",
                      res["summary"])
        # no gate: not counted; `on-error: fail` now applies (was 0)
        self.assertEqual(rc(run(ws, mode="org", repos="r2")), 0)
        self.assertEqual(rc(run(ws, mode="org", repos="r2", **{"on-error": "fail"})), 2)
        # a failed entry that is not `no-verdict` is still not counted
        res = run(ws, mode="org", repos="r1\nnope", **{"fail-on": "any"})
        alone = run(ws, mode="org", repos="r1", **{"fail-on": "any"})
        self.assertEqual((rc(res), res["outputs"]["gate"]), (rc(alone), alone["outputs"]["gate"]))
        self.assertIn("Entries that were not judged (failed 1, duplicates 0, over the limit 0) are not counted",
                      res["summary"])
        # org.json does not depend on the gate (I-3)
        a = run(ws, mode="org", repos="r1\nr2", **{"fail-on": "any"})
        b = run(ws, mode="org", repos="r1\nr2")
        self.assertEqual(read(a["outputs"]["org-path"], "rb"), read(b["outputs"]["org-path"], "rb"))

    def test_diff(self):
        ws = ws_of({"base": GOOD, "head": BAD})
        common = {"mode": "diff", "base-path": "base", "head-path": "head"}
        for fo, jl, want in (("new-findings", "", (1, "fail")), ("new-findings", "false", (0, "pass")),
                             ("", "", (1, "fail")), ("escalation", "false", (0, "pass")), ("none", "", (0, "pass"))):
            res = run(ws, **dict(common, **{"fail-on": fo, "fail-on-judgeability-loss": jl}))
            self.assertEqual((rc(res), res["outputs"]["gate"]), want, (fo, jl))
            self.assertEqual(summary_code(res), want[0])
        res = run(ws, **dict(common, **{"fail-on": "new-findings"}))
        self.assertIn("findings added of severity medium or higher; a side with no verdict", res["summary"])
        self.assertIn("head analysis failure (not compared)", res["summary"])

    def test_diff_gate_function(self):
        doc = {"analysis_failed": {"base": False, "head": True},
               "summary": {"escalation_count": 0, "judgeability_lost_count": 0, "parse_problems_added": 0},
               "findings": {"added": []}}
        h = lambda fo, jl="": gate.diff_hits(doc, gate.diff_settings(fo, "", jl)[0])  # noqa: E731
        self.assertEqual([h(fo)["analysis_failure"] for fo in ("", "new-findings", "escalation,new-findings")],
                         [1, 1, 1])
        self.assertEqual([h(fo, "false")["total"] for fo in ("", "new-findings", "escalation,new-findings")], [0, 0, 0])
        self.assertEqual(h("none")["total"], 0)
        self.assertEqual(gate.describe_diff(gate.diff_settings("", "", "")[0]),
                         "`fail-on: escalation`: escalations and judgeability losses (judgeability-lost cells, parse "
                         "problems added, a side with no verdict)")   # the default wording is unchanged


# ------------------------------------------------------------------------------------------------------------ A-2
OUTSIDE_SETTINGS = '{"permissions":{"allow":["Bash(OUTSIDE_VALUE_7f3a:*)"]},"hooks":{"PostToolUse":[{"hooks":' \
                   '[{"type":"command","command":"OUTSIDE_HOOK_7f3a"}]}]}}'


def link_tree(rel, target_text=OUTSIDE_SETTINGS, inside=False):
    """A workspace whose tree has `rel` as a symbolic link: to a file outside the workspace, or (inside=True) to a
    file inside the tree. Returns (workspace, outside directory)."""
    ws, out = ws_of({"": GIT}), B1.tmp("rg-fix-outside-")
    target = os.path.join(ws, "shared", "x.txt") if inside else os.path.join(out, "x.txt")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(target_text)
    p = os.path.join(ws, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    os.symlink(target, p)
    return ws, out


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class A2LinksOutOfTheTree(unittest.TestCase):
    def test_links_out(self):
        for rel in detect.SURFACE_FILES:
            ws, _ = link_tree(rel)
            self.assertEqual(detect.links_out(ws), [rel])
            ws, _ = link_tree(rel, inside=True)
            self.assertEqual(detect.links_out(ws), [], rel)
        # a directory on the path linked out
        ws, out = ws_of({"": GIT}), B1.tmp("rg-fix-outside-")
        trees.write(out, {"settings.json": OUTSIDE_SETTINGS, "r.mdc": "x\n", "instructions/a.instructions.md": "x\n"},
                    plant=False)
        os.symlink(out, os.path.join(ws, ".claude"))
        os.makedirs(os.path.join(ws, ".cursor"))
        os.symlink(out, os.path.join(ws, ".cursor", "rules"))
        os.symlink(out, os.path.join(ws, ".github"))
        self.assertEqual(detect.links_out(ws), [".claude/settings.json", ".github/instructions", ".cursor/rules"])
        # a file read from a listed directory, linked out on its own
        for rel in (".github/instructions/b.instructions.md", ".cursor/rules/b.mdc"):
            ws, _ = link_tree(rel)
            self.assertEqual(detect.links_out(ws), [rel])
        ws, _ = link_tree(".cursor/rules/readme.md")     # listed by name only, never opened
        self.assertEqual(detect.links_out(ws), [])
        # a dangling link is absent for the detector as well
        ws = ws_of({"": GIT})
        os.symlink(os.path.join(B1.tmp("rg-fix-gone-"), "nope.json"), os.path.join(ws, ".mcp.json"))
        self.assertEqual(detect.links_out(ws), [])

    def test_free_run_publishes_nothing_from_outside(self):
        ws, _ = link_tree(".claude/settings.json")
        res = run(ws, "free")
        raw = res["steps"]["render"]["stdout"] + res["summary"]
        self.assertNotIn("OUTSIDE_", raw)
        self.assertEqual((rc(res), B1.finding_anns(res)), (0, []))
        self.assertIn("No verdict was produced in this run.", res["summary"])
        self.assertTrue(any("the detector was not run: .claude/settings.json resolves outside the tree" in m
                            for m in errors(res)))

    def test_paid_run(self):
        ws, _ = link_tree(".claude/settings.json")
        res = run(ws, **{"fail-on": "any", "out-dir": "o"})
        self.assertEqual((rc(res), res["outputs"]["gate"], res["outputs"]["report-path"]), (1, "error", ""))
        self.assertEqual(os.listdir(os.path.join(ws, "o")), [])
        self.assertNotIn("OUTSIDE_", res["steps"]["render"]["stdout"] + res["summary"])
        # org: the repository is failed (`no-verdict`), the reason goes to the step log
        ws2 = ws_of({"a": GOOD})
        os.makedirs(os.path.join(ws2, "b", ".git"))
        os.symlink(os.path.join(ws, ".claude"), os.path.join(ws2, "b", ".claude"))
        res = run(ws2, mode="org", repos="a\nb", **{"fail-on": "any"})
        self.assertEqual(rc(res), 1)
        self.assertIn("RepoGrant org: b: no verdict (the detector was not run: .claude/settings.json resolves outside "
                      "the tree", res["steps"]["detect"]["stdout"])
        self.assertNotIn("OUTSIDE_", read(res["outputs"]["org-path"]))

    def test_link_inside_the_tree_is_followed(self):
        ws, _ = link_tree(".claude/settings.json", inside=True)
        out = os.path.join(B1.tmp("rg-fix-v-"), "v.json")
        self.assertEqual(detect.run(VENDOR, ws, NAME, out), (True, None))
        self.assertIn("OUTSIDE_VALUE_7f3a", read(out))   # the marker text, here inside the tree
        res = run(ws, **{"out-dir": "o"})
        self.assertEqual(read(res["outputs"]["report-path"], "rb"), read(out, "rb"))   # I-1

    def test_lists_are_the_detectors_reads(self):
        """Run the detector on a tree that holds every surface (and extra files), recording what it opens and the
        directories it walks: they must be SURFACE_FILES and SURFACE_DIRS (plus the root's walk for secret names)."""
        tree = B1.tmp("rg-fix-all-")
        spec = dict(GIT, **{rel: "{}\n" for rel in detect.SURFACE_FILES if rel.endswith(".json")})
        spec.update({rel: "x = 1\n" for rel in detect.SURFACE_FILES if rel.endswith(".toml")})
        spec.update({rel: "Do not run anything.\n" for rel in detect.SURFACE_FILES if rel.endswith(".md")})
        spec.update({".github/instructions/a.instructions.md": "x\n", ".cursor/rules/r.mdc": "x\n",
                     ".cursor/rules/n.md": "x\n", "docs/other.md": "x\n", ".env": "K=1\n", "src/a.json": "{}\n"})
        trees.write(tree, spec, plant=False)
        probe = ("import builtins, json, os, sys, runpy; sys.path[0] = os.getcwd(); seen = {'open': [], 'walk': []}\n"
                 "root = os.path.realpath(sys.argv[1]); o, w = builtins.open, os.walk\n"
                 "def rel(p): return os.path.relpath(os.path.realpath(p), root).replace(os.sep, '/')\n"
                 "def op(p, *a, **k):\n"
                 "    if isinstance(p, str) and os.path.realpath(p).startswith(root): seen['open'].append(rel(p))\n"
                 "    return o(p, *a, **k)\n"
                 "def wk(top, *a, **k):\n"
                 "    seen['walk'].append(rel(top)); return w(top, *a, **k)\n"
                 "builtins.open, os.walk = op, wk\n"
                 "sys.argv = ['repogrant', 'check', sys.argv[1], '--name=x']\n"
                 "try:\n    runpy.run_module('repogrant', run_name='__main__', alter_sys=True)\n"
                 "except SystemExit: pass\n"
                 "sys.stderr.write('SEEN' + json.dumps(seen))\n")
        p = subprocess.run([PY, "-E", "-s", "-X", "utf8", "-c", probe, tree], cwd=VENDOR, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        seen = json.loads(p.stderr.decode("utf-8").split("SEEN", 1)[1])
        listed = {".github/instructions/a.instructions.md", ".cursor/rules/r.mdc"}   # read, not only listed
        self.assertEqual(set(seen["open"]), set(detect.SURFACE_FILES) | listed)
        self.assertEqual(set(seen["walk"]) - {"."}, {d for d, _suffix in detect.SURFACE_DIRS})
        for d, suffix in detect.SURFACE_DIRS:   # every file it opens there has the suffix checked by links_out
            self.assertTrue(all(f.endswith(suffix) for f in listed if f.startswith(d + "/")), d)


# ------------------------------------------------------------------------------------------------------------ A-3
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class A3OutDirLinks(unittest.TestCase):
    def victim_dir(self):
        v = B1.tmp("rg-fix-victim-")
        for n in ("report.json", "junit.xml", "repogrant.sarif", "keep.txt"):
            with open(os.path.join(v, n), "w", encoding="utf-8") as fh:
                fh.write("PRECIOUS %s\n" % n)
        return v

    def assert_untouched(self, v):
        self.assertEqual(sorted(os.listdir(v)), ["junit.xml", "keep.txt", "repogrant.sarif", "report.json"])
        for n in os.listdir(v):
            self.assertEqual(read(os.path.join(v, n)), "PRECIOUS %s\n" % n)

    def test_case_a_out_dir_is_a_link(self):
        for spec in (GOOD, BAD):   # with a verdict (writes), without (removals: case C)
            ws, v = ws_of({"": spec}), self.victim_dir()
            os.symlink(v, os.path.join(ws, "rg-out"))
            res = run(ws, **{"out-dir": "rg-out", "fail-on": "any"})
            self.assert_untouched(v)
            self.assertEqual(res["outputs"]["report-path"], "")
            self.assertTrue(any("out-dir passes through a symbolic link in the workspace (rg-out)" in m
                                for m in errors(res)), errors(res))
            self.assertEqual((rc(res), summary_code(res)), (1, 1))
            # deeper, and `..` that would resolve through the link
            res = run(ws, **{"out-dir": "rg-out/sub"})
            self.assert_untouched(v)
            res = run(ws, **{"out-dir": "rg-out/../plain"})
            self.assert_untouched(v)
            if spec is GOOD:
                self.assertEqual(res["outputs"]["report-path"], os.path.join(ws, "plain", "report.json"))

    def test_case_b_file_links(self):
        ws, v = ws_of({"": GOOD}), self.victim_dir()
        os.makedirs(os.path.join(ws, "rg-out"))
        os.symlink(os.path.join(v, "report.json"), os.path.join(ws, "rg-out", "report.json"))
        os.symlink(os.path.join(v, "repogrant.sarif"), os.path.join(ws, "rg-out", "repogrant.sarif.tmp"))
        os.symlink(os.path.join(v, "junit.xml"), os.path.join(ws, "rg-out", "junit.xml.tmp"))
        res = run(ws, **{"out-dir": "rg-out"})
        self.assert_untouched(v)
        rp = res["outputs"]["report-path"]
        self.assertFalse(os.path.islink(rp))
        self.assertEqual(json.loads(read(rp))["report_version"], "1.0")
        self.assertEqual(sorted(os.listdir(os.path.join(ws, "rg-out"))), ["junit.xml", "repogrant.sarif",
                                                                         "report.json"])

    def test_org_and_diff(self):
        ws, v = ws_of({"r1": GOOD, "base": GOOD, "head": GOOD}), self.victim_dir()
        os.makedirs(os.path.join(ws, "o"))
        os.symlink(v, os.path.join(ws, "o", "reports"))
        res = run(ws, mode="org", repos="r1", **{"out-dir": "o"})
        self.assert_untouched(v)
        self.assertEqual(res["outputs"]["org-path"], "")
        self.assertTrue(any("reports in out-dir is a symbolic link" in m for m in errors(res)))
        os.symlink(v, os.path.join(ws, "d"))
        res = run(ws, mode="diff", **{"base-path": "base", "head-path": "head", "out-dir": "d",
                                      "keep-reports": "true"})
        self.assert_untouched(v)
        self.assertEqual(res["outputs"]["diff-path"], "")

    def test_out_dir_outside_the_workspace_is_unchanged(self):
        ws, d = ws_of({"": GOOD}), B1.tmp("rg-fix-abs-")
        res = run(ws, **{"out-dir": d})
        self.assertEqual(res["outputs"]["report-path"], os.path.join(d, "report.json"))
        self.assertEqual(errors(res), [])


# ------------------------------------------------------------------------------------------------------------ A-4
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class A4LineBreakInOutputs(unittest.TestCase):
    def test_exit_code_is_kept(self):
        ws = ws_of({"": GOOD})
        base = B1.tmp("rg-fix-nl-")
        for sep in ("\n", "\r"):
            for on_error, want in (("", 1), ("fail", 2)):
                res = run(ws, **{"fail-on": "any", "out-dir": base + "/a" + sep + "b", "on-error": on_error})
                self.assertEqual((rc(res), summary_code(res)), (want, want), (repr(sep), on_error))
                self.assertEqual((res["outputs"]["gate"], res["outputs"]["finding-count"]), ("fail", "3"))
                self.assertEqual([res["outputs"][k] for k in ("report-path", "sarif-path", "junit-path")],
                                 ["", "", ""])
                self.assertIn("internal error in render: the step output `report-path` holds a line break and is "
                              "left empty", errors(res))
        ws = ws_of({"r1": GOOD})
        res = run(ws, mode="org", repos="r1", **{"fail-on": "any", "out-dir": base + "/o\nx"})
        self.assertEqual((rc(res), summary_code(res), res["outputs"]["gate"]), (1, 1, "fail"))

    def test_checked_outputs(self):
        work = B1.tmp("rg-fix-work-")
        got = M.checked_outputs(work, {"a": "x", "b": "y\nz", "c": 3})
        self.assertEqual(list(got.items()), [("a", "x"), ("b", ""), ("c", "3")])
        self.assertEqual([e["message"] for e in M.W.errors(work)],
                         ["the step output `b` holds a line break and is left empty"])


if __name__ == "__main__":
    unittest.main()
