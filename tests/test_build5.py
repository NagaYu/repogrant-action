"""Build 5 tests (BUSINESS-PHASE2-5.md): T-7 — the organisation-wide scan (`mode: org`, paid): the inputs `repos` /
`repos-file` / `max-repos` (§5.1 cases A and B), the per-entry rules (failed, duplicate, skipped_over_limit, nesting),
org.json (`repogrant.org-scan/v1`) and reports/<n>.json, the summary, the outputs and exit codes, I-1 for
each repository and I-3 for org.json (same bytes whatever the licence state, key and time).

Build-5 follow-up (owner decision 2026-11-29, RG BR-35): the org gate (`OrgGate`): `fail-on` / `fail-on-severity` as
in scan, exit 1 when any one judged repository hits; failed / duplicate / over-the-limit entries are not counted;
org.json does not change with the gate settings. Assertions of build 5 that checked "no gate" (`gate` `off`, the
"has no gate" warnings and summary line) were updated to the gate's result (RG BR-38).

  python3.12 -m unittest discover -s action/tests -v
"""
import json
import os
import re
import shutil
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import harness  # noqa: E402
import licence_harness as H  # noqa: E402
import run_local  # noqa: E402
import test_build1 as B1  # noqa: E402
import test_build2 as B2  # noqa: E402
import trees  # noqa: E402
from wrapper import detect, gate, licence_state, org, org_render, render, selection  # noqa: E402

PY = B1.PY
NAME = "acme/org-runner"
VENDOR = B1.VENDOR
GIT = {".git/HEAD": "ref: refs/heads/main\n"}
MEASURED = {}


def tearDownModule():
    B1.tearDownModule()
    H.cleanup()
    if MEASURED:
        sys.stderr.write("\nbuild-5 measured: %s\n" % json.dumps(MEASURED, sort_keys=True))


def T(spec):
    return dict(GIT, **spec)


# Synthetic repositories (all content written for these tests).
EMPTY = T({"README.md": "nothing\n"})
CODEX_NEVER = T({".codex/config.toml": 'approval_policy = "never"\n'})
CLAUDE_NPM = T({".claude/settings.json": json.dumps({"permissions": {"allow": ["Bash(npm test)"]}})})
CLAUDE_BAD = T({".claude/settings.json": "{ not json"})


def org_ws(spec_by_dir, files=None):
    """A workspace with one clone per entry of spec_by_dir ({relative dir: tree spec}) and extra files."""
    ws = B1.tmp("rg-ws-org-")
    for d, spec in spec_by_dir.items():
        trees.write(os.path.join(ws, *d.split("/")), spec)
    for rel, text in (files or {}).items():
        p = os.path.join(ws, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    return ws


def paid(ws, inputs, **kw):
    return harness.run(PY, ws, "paid", NAME, inputs=dict({"mode": "org"}, **inputs), **kw)


def rc(res):
    return res["steps"]["render"]["rc"]


def read(p, mode="r"):
    return B2.read(p, mode)


def odoc(res):
    return json.loads(read(res["outputs"]["org-path"]))


def lines(*xs):
    return "\n".join(xs) + "\n"


def verdict_bytes(spec, name):
    d = B1.tmp("rg-v-")
    trees.write(d, spec, plant=False)
    out = os.path.join(B1.tmp("rg-vo-"), "v.json")
    ok, msg = detect.run(VENDOR, d, name, out)
    assert ok, msg
    return read(out, "rb")


def drop(names):
    """after_step hook: remove the named repositories' trees between select and detect (the detector exits 2)."""
    def hook(step, work):
        if step == "select":
            sel = json.loads(read(os.path.join(work, "selection.json")))
            for t in sel["trees"]:
                if t["name"] in names:
                    shutil.rmtree(t["tree"])
    return hook


def by_name(doc, key="repos"):
    return {x["name"]: x for x in doc[key]}


# ------------------------------------------------------------------------------------------------ inputs (units)
class InputParsing(unittest.TestCase):
    def test_repos_lines(self):
        self.assertEqual(org.repos_lines("a\n\n  b/c  \r\n\t\n#d\n"), ["a", "b/c", "#d"])   # `#` only in the file
        self.assertEqual(org.repos_lines(""), [])

    def test_file_lines(self):
        self.assertEqual(org.file_lines("# c\n\na\n  # also a comment\n b \r\nc#d\n"), ["a", "b", "c#d"])

    def test_max_repos(self):
        self.assertEqual(org.DEFAULT_MAX_REPOS, 100)
        self.assertEqual(org.parse_max_repos(""), (100, None))
        self.assertEqual(org.parse_max_repos(" 3 "), (3, None))
        self.assertEqual(org.parse_max_repos("1000"), (1000, None))
        for bad in ("0", "-1", "1.5", "abc", "1e2", "+3", "３"):
            n, err = org.parse_max_repos(bad)
            self.assertIsNone(n, bad)
            self.assertIn("`max-repos`", err)

    def test_repos_then_file(self):
        """RG J-69: `repos` first, then the file, each in its own order."""
        ws = org_ws({"a": EMPTY, "b": EMPTY, "c": EMPTY}, {"list.txt": lines("# x", "c", "", "a/")})
        sel = selection.select("paid", ws, {"mode": "org", "repos": "b\na", "repos_file": "list.txt"}, NAME)
        self.assertEqual([(e["name"], e["source"], e["status"]) for e in sel["entries"]],
                         [("b", "repos", "judge"), ("a", "repos", "judge"), ("c", "repos-file", "judge"),
                          ("a/", "repos-file", "duplicate")])
        self.assertEqual([t["name"] for t in sel["trees"]], ["b", "a", "c"])
        self.assertEqual(sel["org_input"], {"repos": ["b", "a"], "repos_file": "list.txt",
                                            "repos_file_entries": ["c", "a/"], "max_repos": 100})

    def test_free_tier_is_unchanged(self):
        ws = org_ws({"a": EMPTY})
        sel = selection.select("free", ws, {"mode": "org", "repos": "a", "max_repos": "x"}, NAME)
        self.assertEqual((sel["mode"], sel["input_errors"]), ("scan", []))
        self.assertIn("`mode: org` needs a paid licence; the free tier ran `scan` of the working tree", sel["warnings"])
        self.assertIn("`repos` is ignored in the free tier", sel["warnings"])
        self.assertIn("`max-repos` is ignored in the free tier", sel["warnings"])


# ------------------------------------------------------------------------------------------------ input errors (exit 2)
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class OrgInputErrors(unittest.TestCase):
    def assert_input_error(self, ws, inputs, needle):
        res = paid(ws, dict({"out-dir": "o"}, **inputs))
        self.assertEqual((rc(res), res["outputs"]["gate"], res["outputs"]["org-path"]), (2, "error", ""), inputs)
        self.assertEqual((res["outputs"]["repo-count"], res["outputs"]["finding-count"]), ("", ""))
        self.assertTrue(any(needle in a["message"] and a["props"]["title"] == "RepoGrant input error"
                            for a in res["annotations"]), (needle, [a["message"] for a in res["annotations"]]))
        self.assertFalse(os.path.exists(os.path.join(ws, "o", "org.json")))
        self.assertEqual([s["rc"] for n, s in res["steps"].items() if n != "render"], [0, 0, 0, 0])
        self.assertIn("Not evaluated: input error (nothing was checked). Exit code 2.", res["summary"])
        return res

    def test_no_entries(self):
        ws = org_ws({"a": EMPTY}, {"empty.txt": lines("# only comments", "", "   ")})
        for inp in ({}, {"repos": "\n  \n"}, {"repos-file": "empty.txt"}, {"repos": "\n", "repos-file": "empty.txt"}):
            self.assert_input_error(ws, inp, "`mode: org` needs at least one repository path")

    def test_bad_repos_file(self):
        ws = org_ws({"a": EMPTY}, {"bin.txt": ""})
        with open(os.path.join(ws, "bin.txt"), "wb") as fh:
            fh.write(b"a\n\xff\xfe\n")
        outside = B1.tmp("rg-outside-")
        with open(os.path.join(outside, "l.txt"), "w") as fh:
            fh.write("a\n")
        os.symlink(os.path.join(outside, "l.txt"), os.path.join(ws, "link.txt"))
        for raw, needle in (("/etc/hosts", "must be relative to the workspace"), ("../l.txt", "is outside the workspace"),
                            ("link.txt", "is outside the workspace"), ("missing.txt", "is not a file"),
                            ("a", "is not a file"), (".", "is outside the workspace"),
                            ("bin.txt", "is not UTF-8 text")):
            self.assert_input_error(ws, {"repos": "a", "repos-file": raw}, needle)

    def test_bad_max_repos_and_on_error(self):
        ws = org_ws({"a": EMPTY})
        self.assert_input_error(ws, {"repos": "a", "max-repos": "0"}, "`max-repos` '0' is not a whole number")
        self.assert_input_error(ws, {"repos": "a", "on-error": "maybe"}, "`on-error` 'maybe' is not one of warn, fail")

    def test_nested(self):
        """Design §5.1 / T-7 end condition: nesting is an input error (exit 2), including the workspace `.`."""
        ws = org_ws({"a": EMPTY, "a/inner": EMPTY, "b": EMPTY})
        self.assert_input_error(ws, {"repos": "a\na/inner"}, "`a/inner` is inside `a`")
        self.assert_input_error(ws, {"repos": "a/inner\nb\na"}, "`a/inner` is inside `a`")
        trees.write(ws, GIT, plant=False)        # the workspace itself is a clone now
        self.assert_input_error(ws, {"repos": ".\nb"}, "`b` is inside `.`")
        # an invalid or duplicate entry takes no part in the nesting check
        os.remove(os.path.join(ws, ".git", "HEAD"))
        os.rmdir(os.path.join(ws, ".git"))
        res = paid(ws, {"repos": ".\nb\nb/"})
        self.assertEqual(rc(res), 0)
        self.assertEqual([(x["name"], x["reason"]) for x in odoc(res)["failed"]], [(".", "no-git-directory")])


# ------------------------------------------------------------------------------------------------ per-entry rules
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Entries(unittest.TestCase):
    def test_failed_entries_are_recorded_and_the_rest_go_on(self):
        ws = org_ws({"good": trees.DEMO, "nogit": {"README.md": "x\n"}, "wt": {"README.md": "x\n"}})
        with open(os.path.join(ws, "wt", ".git"), "w") as fh:
            fh.write("gitdir: /somewhere/else\n")
        with open(os.path.join(ws, "afile"), "w") as fh:
            fh.write("x\n")
        outside = B1.tmp("rg-outside-")
        trees.write(outside, EMPTY)
        os.symlink(outside, os.path.join(ws, "escape"))
        res = paid(ws, {"repos": lines("good", "nogit", "wt", "afile", "missing", "/abs/path", "../up", "escape"),
                        "on-error": "fail"})
        self.assertEqual((rc(res), res["outputs"]["gate"]), (0, "pass"))
        d = odoc(res)
        self.assertEqual([(x["name"], x["reason"], x["input_index"]) for x in d["failed"]],
                         [("nogit", "no-git-directory", 1), ("wt", "git-not-a-directory", 2),
                          ("afile", "not-a-directory", 3), ("missing", "not-a-directory", 4),
                          ("/abs/path", "absolute-path", 5), ("../up", "outside-workspace", 6),
                          ("escape", "outside-workspace", 7)])
        for x in d["failed"]:
            self.assertEqual(x["detail"], org.FAILED_REASONS[x["reason"]])
        self.assertEqual(d["counts"], {"requested": 8, "judged": 1, "failed": 7, "duplicates": 0,
                                       "skipped_over_limit": 0})
        self.assertEqual([r["name"] for r in d["repos"]], ["good"])
        # every failed entry is named with its reason in the summary; none is an internal error
        for x in d["failed"]:
            self.assertIn("`%s` (entry %d, repos) — `%s`" % (x["name"], x["input_index"] + 1, x["reason"]),
                          res["summary"])
        self.assertFalse(any(a["props"].get("title") == "RepoGrant" for a in res["annotations"]))

    def test_symlink_inside_the_workspace_is_followed(self):
        ws = org_ws({"real": CODEX_NEVER})
        os.symlink(os.path.join(ws, "real"), os.path.join(ws, "alias"))
        d = odoc(paid(ws, {"repos": "alias"}))
        self.assertEqual([(r["name"], r["target"]) for r in d["repos"]], [("alias", "alias")])

    def test_duplicates(self):
        ws = org_ws({"a": trees.DEMO, "b": EMPTY}, {"l.txt": lines("./a", "b")})
        os.symlink(os.path.join(ws, "a"), os.path.join(ws, "a-link"))
        res = paid(ws, {"repos": lines("a", "a/", "b", "a-link", "missing", "missing/"), "repos-file": "l.txt",
                        "out-dir": "o"})
        d = odoc(res)
        self.assertEqual([(x["name"], x["duplicate_of"], x["duplicate_of_name"], x["source"]) for x in d["duplicates"]],
                         [("a/", 0, "a", "repos"), ("a-link", 0, "a", "repos"), ("missing/", 4, "missing", "repos"),
                          ("./a", 0, "a", "repos-file"), ("b", 2, "b", "repos-file")])
        self.assertEqual(d["counts"], {"requested": 8, "judged": 2, "failed": 1, "duplicates": 5,
                                       "skipped_over_limit": 0})
        # not judged twice, not counted twice
        self.assertEqual(sorted(os.listdir(os.path.join(ws, "o", "reports"))), ["0.json", "1.json"])
        one = json.loads(verdict_bytes(trees.DEMO, "a"))["summary"]["total_findings"]
        self.assertEqual(d["totals"]["total_findings"], one + json.loads(verdict_bytes(EMPTY, "b"))["summary"][
            "total_findings"])
        self.assertEqual(res["outputs"]["finding-count"], str(d["totals"]["total_findings"]))
        self.assertIn("`a-link` (entry 4, repos) — the same directory as entry 1 `a`", res["summary"])

    def test_max_repos(self):
        ws = org_ws({"r%d" % i: EMPTY for i in range(5)})
        res = paid(ws, {"repos": lines("bad", "r0", "r0", "r1", "r2", "r3", "r4"), "max-repos": "2", "out-dir": "o"})
        d = odoc(res)
        # failed entries and duplicates do not use up the limit; the rest stay in input order
        self.assertEqual(sorted(r["name"] for r in d["repos"]), ["r0", "r1"])
        self.assertEqual([(x["name"], x["input_index"]) for x in d["skipped_over_limit"]],
                         [("r2", 4), ("r3", 5), ("r4", 6)])
        self.assertEqual(d["counts"], {"requested": 7, "judged": 2, "failed": 1, "duplicates": 1,
                                       "skipped_over_limit": 3})
        self.assertEqual((rc(res), res["outputs"]["repo-count"]), (0, "2"))
        self.assertEqual(d["input"]["max_repos"], 2)
        self.assertIn("### Over the limit (not judged; `max-repos` 2) (3)", res["summary"])
        for n in ("r2", "r3", "r4"):
            self.assertIn("- `%s` (entry" % n, res["summary"])

    def test_detector_failure_is_a_failed_repository(self):
        # RG A-1 (2026-12-20): the failed run is also one internal error (no path, no stderr), so `on-error: fail`
        # gives 2; before: (0, "pass") for both and no internal error. No gate here (`fail-on` none): not counted.
        for on_error, want in (("warn", 0), ("fail", 2)):
            ws = org_ws({"a": trees.DEMO, "b": CODEX_NEVER, "c": EMPTY})
            res = paid(ws, {"repos": "a\nb\nc", "on-error": on_error}, after_step=drop({"b"}))
            self.assertEqual((rc(res), res["outputs"]["gate"]), (want, "pass"), on_error)
            d = odoc(res)
            self.assertEqual([(x["name"], x["reason"]) for x in d["failed"]], [("b", "no-verdict")])
            self.assertEqual(sorted(r["name"] for r in d["repos"]), ["a", "c"])
            self.assertEqual([a["message"] for a in res["annotations"] if "internal error" in a["message"]],
                             ["internal error in render: 1 repository gave no verdict (listed under Failed, reason "
                              "`no-verdict`)"])
            # the detector's message goes to the detect step's log only
            self.assertIn("RepoGrant org: b: no verdict (detector exited with 2", res["steps"]["detect"]["stdout"])
            self.assertNotIn("::", res["steps"]["detect"]["stdout"])

    def test_every_repository_fails(self):
        ws = org_ws({"a": EMPTY})
        res = paid(ws, {"repos": "a\nnope", "out-dir": "o"}, after_step=drop({"a"}))
        d = odoc(res)
        self.assertEqual((rc(res), res["outputs"]["repo-count"], res["outputs"]["finding-count"]), (0, "0", "0"))
        self.assertEqual((d["repos"], d["counts"]["failed"]), ([], 2))
        self.assertEqual(os.listdir(os.path.join(ws, "o", "reports")), [])

    def test_name_is_the_entry_as_given_and_trees_are_not_imported(self):
        ws = org_ws({"team/one": CODEX_NEVER, "two": EMPTY})
        res = paid(ws, {"repos": " team/one/ \n./two", "out-dir": "o"})
        d = odoc(res)
        for r in d["repos"]:
            v = json.loads(read(os.path.join(ws, "o", r["report"])))
            self.assertEqual(v["target"], r["name"])
        self.assertEqual(sorted(r["name"] for r in d["repos"]), ["./two", "team/one/"])
        self.assertEqual(trees.imported_markers(ws), [])     # the planted json.py etc. were never imported


# ------------------------------------------------------------------------------------------------ org.json, I-1
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class OrgDocument(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = org_ws({"demo": trees.DEMO, "codex": CODEX_NEVER, "npm": CLAUDE_NPM, "bad": CLAUDE_BAD,
                         "empty-b": EMPTY, "empty-a": EMPTY, "hostile": trees.HOSTILE})
        cls.inputs = {"repos": lines("npm", "codex", "empty-b", "demo", "bad"), "repos-file": "l.txt",
                      "out-dir": "o"}
        with open(os.path.join(cls.ws, "l.txt"), "w") as fh:
            fh.write(lines("# more", "empty-a", "hostile", "nope"))
        cls.res = paid(cls.ws, cls.inputs)
        cls.doc = odoc(cls.res)

    def test_shape(self):
        d = self.doc
        self.assertEqual(sorted(d), ["counts", "duplicates", "failed", "input", "repos", "schema",
                                     "skipped_over_limit", "tool_labels", "totals"])
        self.assertEqual(d["schema"], "repogrant.org-scan/v1")
        self.assertEqual(sorted(d["totals"]), ["cross_tool_findings", "findings_by_check", "findings_by_severity",
                                               "findings_by_tool", "not_judgeable_count", "parse_problem_count",
                                               "repos_with_findings", "total_findings", "worst_by_tool"])
        self.assertEqual(d["counts"], {"requested": 8, "judged": 7, "failed": 1, "duplicates": 0,
                                       "skipped_over_limit": 0})
        self.assertEqual(sum(d["counts"][k] for k in ("judged", "failed", "duplicates", "skipped_over_limit")),
                         d["counts"]["requested"])

    def test_order_and_report_files(self):
        """repos[]: total findings descending, then name ascending; repos[n] -> reports/<n>.json."""
        d = self.doc
        keys = [(-r["total_findings"], r["name"]) for r in d["repos"]]
        self.assertEqual(keys, sorted(keys))
        names = [r["name"] for r in d["repos"]]
        ea, eb = by_name(d)["empty-a"], by_name(d)["empty-b"]
        self.assertEqual(ea["total_findings"], eb["total_findings"])          # a tie, broken by the name
        self.assertEqual(names.index("empty-b"), names.index("empty-a") + 1)
        self.assertEqual(names[0], "demo")
        self.assertEqual([r["report"] for r in d["repos"]], ["reports/%d.json" % n for n in range(len(d["repos"]))])
        self.assertEqual(sorted(os.listdir(os.path.join(self.ws, "o"))), ["org.json", "reports"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.ws, "o", "reports"))),
                         sorted("%d.json" % n for n in range(len(d["repos"]))))
        import hashlib
        for r in d["repos"]:
            data = read(os.path.join(self.ws, "o", r["report"]), "rb")
            self.assertEqual(hashlib.sha256(data).hexdigest(), r["report_sha256"])
            v = json.loads(data)
            self.assertEqual((v["target"], v["summary"]["total_findings"]), (r["name"], r["total_findings"]))

    def test_i1_reports_equal_the_published_cli(self):
        ref = B2.ref_dir()
        if ref is None:
            self.skipTest(B1.NEEDS_EXPORT)
        for r in self.doc["repos"]:
            self.assertEqual(read(os.path.join(self.ws, "o", r["report"]), "rb"),
                             harness.cli(PY, ref, os.path.join(self.ws, r["name"]), r["name"])[1], r["name"])

    def test_totals_are_sums_of_the_verdicts(self):
        d = self.doc
        vs = [json.loads(read(os.path.join(self.ws, "o", r["report"]))) for r in d["repos"]]
        fs = [f for v in vs for f in v["findings"]]
        t = d["totals"]
        self.assertEqual(t["total_findings"], len(fs))
        self.assertEqual(t["total_findings"], sum(r["total_findings"] for r in d["repos"]))
        for k in ("high", "medium", "info"):
            self.assertEqual(t["findings_by_severity"].get(k, 0), sum(1 for f in fs if f["severity"] == k))
        for k in org.CHECKS:
            self.assertEqual(t["findings_by_check"].get(k, 0), sum(1 for f in fs if f["check"] == k))
        for tool in t["findings_by_tool"]:
            self.assertEqual(t["findings_by_tool"][tool],
                             sum(1 for f in fs if f.get("tool") == tool or tool in (f.get("tools") or [])))
        self.assertEqual(t["cross_tool_findings"], sum(1 for f in fs if not f.get("tool")))
        self.assertEqual(t["not_judgeable_count"], sum(len(v["not_judgeable"]) for v in vs))
        self.assertEqual(t["parse_problem_count"],
                         sum(len(x["parse_problems"]) for v in vs for x in v["tools"].values()))
        self.assertGreater(t["parse_problem_count"], 0)                   # the broken .claude/settings.json
        self.assertEqual(by_name(d)["bad"]["parse_problem_count"], 1)
        self.assertEqual(t["repos_with_findings"], sum(1 for r in d["repos"] if r["total_findings"]))
        self.assertEqual(self.res["outputs"]["finding-count"], str(t["total_findings"]))
        self.assertEqual(self.res["outputs"]["repo-count"], "7")

    def test_worst_by_tool(self):
        w = self.doc["totals"]["worst_by_tool"]
        self.assertEqual(w["codex"]["command_execution"]["levels"], ["unrestricted"])
        self.assertEqual(w["claude_code"]["auto_approval"]["levels"], ["present"])
        # copilot's egress is a level the order table does not rank
        self.assertEqual(w["copilot"]["network_egress"]["unordered_levels"],
                         ["firewall+recommended-allowlist (platform-side)"])
        self.assertEqual(w["copilot"]["network_egress"]["levels"], [])
        vs = [json.loads(read(os.path.join(self.ws, "o", r["report"]))) for r in self.doc["repos"]]
        for tool, dims in w.items():
            for dim, c in dims.items():
                cells = [x for v in vs for x in v["tools"].get(tool, {}).get("authority", [])
                         if x["dimension"] == dim]
                self.assertEqual(c["not_judgeable_repos"], sum(1 for x in cells if x["level"] == "not-judgeable"))
                self.assertEqual(c["repo_count"], sum(1 for x in cells if x["level"] in c["levels"]))

    def test_no_paths_key_or_licence_in_org_json(self):
        text = read(self.res["outputs"]["org-path"])
        for needle in (self.ws, os.path.realpath(self.ws), "licence", "PAID_", "FREE_", harness.DUMMY_KEY,
                       self.res["runner_temp"]):
            self.assertNotIn(needle, text)
        self.assertEqual(text, org.dumps(json.loads(text)))
        # no absolute path at all, other than an entry given as one (there is none here)
        doc = json.loads(text)
        given = set(doc["input"]["repos"]) | set(doc["input"]["repos_file_entries"])

        def strings(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    yield k
                    yield from strings(v)
            elif isinstance(x, list):
                for v in x:
                    yield from strings(v)
            elif isinstance(x, str):
                yield x
        for s in strings(doc):
            self.assertFalse((s.startswith("/") or ACTION in s or HERE in s) and s not in given, s)

    def test_summary(self):
        s = self.res["summary"]
        self.assertIn("## RepoGrant org scan — acme/org-runner", s)
        self.assertIn("> **Paid tier — `mode: org`** (as given to the wrapper's entry; no licence step ran). 7 of 8 "
                      "repositories judged.", s)
        self.assertIn("`fail-on: none` (report only) → **pass**: 0 of 7 judged repositories hit the gate (0 finding(s) "
                      "in all). Exit code 0.", s)
        self.assertNotIn("has no gate", s)
        self.assertIn("### Totals", s)
        self.assertIn("### Repositories (7 judged)", s)
        for n, r in enumerate(self.doc["repos"]):
            self.assertIn("| %d | `%s` | %d |" % (n, r["name"], r["total_findings"]), s)
        self.assertIn("- `nope` (entry 8, repos-file) — `not-a-directory`", s)
        self.assertNotIn("not in this build", s)
        # no finding annotations, no SARIF / JUnit
        self.assertEqual(B1.finding_anns(self.res), [])
        self.assertEqual([a for a in self.res["annotations"] if a["level"] == "error"], [])
        self.assertEqual((self.res["outputs"]["sarif-path"], self.res["outputs"]["junit-path"],
                          self.res["outputs"]["report-path"]), ("", "", ""))
        self.assertEqual(set(self.res["outputs"]), {"org-path", "report-path", "sarif-path", "junit-path",
                                                    "repo-count", "finding-count", "gate"})

    def test_hostile_text_is_escaped(self):
        for line in self.res["steps"]["render"]["stdout"].splitlines():
            self.assertFalse(line.startswith("::") and "pwned" in line, line)
        self.assertNotIn("<script>", self.res["summary"])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class GateAndOutputs(unittest.TestCase):
    def test_judgeability_loss_is_ignored_with_a_warning(self):
        """diff only (as in scan): a warning, whatever its value; the gate is applied from fail-on as usual."""
        ws = org_ws({"demo": trees.DEMO})
        for val, fail_on, expect in (("true", "", (0, "pass")), ("bogus", "any", (1, "fail"))):
            res = paid(ws, {"repos": "demo", "fail-on": fail_on, "fail-on-judgeability-loss": val})
            self.assertEqual((rc(res), res["outputs"]["gate"]), expect, val)
            msgs = [a["message"] for a in res["annotations"]]
            self.assertIn("`fail-on-judgeability-loss` is ignored: it applies to `mode: diff` only", msgs)
            self.assertFalse(any("has no gate" in m for m in msgs), msgs)

    def test_ignored_inputs(self):
        ws = org_ws({"demo": EMPTY})
        res = paid(ws, {"repos": "demo", "path": "demo", "base-path": "a", "head-path": "b", "keep-reports": "true"})
        msgs = [a["message"] for a in res["annotations"]]
        for needle in ("`path` is ignored with `mode: org` (the trees are `repos` and `repos-file`)",
                       "`base-path` is ignored with `mode: org`", "`head-path` is ignored with `mode: org`",
                       "`keep-reports` is ignored: it applies to `mode: diff` only (org always writes "
                       "reports/<n>.json)"):
            self.assertIn(needle, msgs)
        self.assertEqual(rc(res), 0)

    def test_stale_reports_are_removed(self):
        ws = org_ws({"a": trees.DEMO, "b": CODEX_NEVER, "c": EMPTY})
        rd = os.path.join(ws, "o", "reports")
        paid(ws, {"repos": "a\nb\nc", "out-dir": "o"})
        self.assertEqual(sorted(os.listdir(rd)), ["0.json", "1.json", "2.json"])
        with open(os.path.join(rd, "notes.txt"), "w") as fh:
            fh.write("customer's file\n")
        with open(os.path.join(ws, "o", "report.json"), "w") as fh:
            fh.write("{}\n")
        res = paid(ws, {"repos": "c", "out-dir": "o"})
        self.assertEqual(sorted(os.listdir(rd)), ["0.json", "notes.txt"])
        self.assertEqual(json.loads(read(os.path.join(rd, "0.json")))["target"], "c")
        self.assertEqual(odoc(res)["repos"][0]["report"], "reports/0.json")
        # an input error removes org.json and the numbered reports; other files stay
        paid(ws, {"repos": "", "out-dir": "o"})
        self.assertEqual(sorted(os.listdir(os.path.join(ws, "o"))), ["report.json", "reports"])
        self.assertEqual(os.listdir(rd), ["notes.txt"])

    def test_default_out_dir(self):
        ws = org_ws({"a": EMPTY})
        res = paid(ws, {"repos": "a"})
        self.assertEqual(res["outputs"]["org-path"], os.path.join(res["runner_temp"], "repogrant-out", "org.json"))

    def test_scan_and_diff_are_unchanged_by_org(self):
        """The paid scan keeps report.json, SARIF and JUnit; the band no longer says org is missing."""
        ws = B1.workspace(trees.DEMO)
        res = harness.run(PY, ws, "paid", NAME, inputs={"out-dir": "o"})
        self.assertEqual(sorted(os.listdir(os.path.join(ws, "o"))), ["junit.xml", "repogrant.sarif", "report.json"])
        self.assertNotIn("org-path", res["outputs"])
        self.assertIn("> **Paid tier** (as given to the wrapper's entry; no licence step ran).\n", res["summary"])


# ------------------------------------------------------------------------------------------------ I-3
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Invariants5(unittest.TestCase):
    def test_build_is_a_pure_function(self):
        entries = [{"index": 0, "name": "x", "source": "repos", "status": "judge"},
                   {"index": 1, "name": "y", "source": "repos", "status": "judge"},
                   {"index": 2, "name": "z", "source": "repos-file", "status": "failed", "reason": "no-git-directory"},
                   {"index": 3, "name": "x/", "source": "repos-file", "status": "duplicate", "duplicate_of": 0}]
        inp = {"repos": ["x", "y"], "repos_file": "f", "repos_file_entries": ["z", "x/"], "max_repos": 100}
        vx, vy = verdict_bytes(trees.DEMO, "x"), verdict_bytes(EMPTY, "y")
        a, ba = org.build(inp, entries, {0: vx, 1: vy})
        b, bb = org.build(dict(inp), [dict(e) for e in entries], {1: vy, 0: vx})
        self.assertEqual(org.dumps(a), org.dumps(b))
        self.assertEqual((ba, bb), ([vx, vy], [vx, vy]))
        # a verdict that is not a report_version 1.0 document is a failed repository
        c, bc = org.build(inp, entries, {0: vx, 1: b"{\"report_version\": \"2.0\"}"})
        self.assertEqual([(x["name"], x["reason"]) for x in c["failed"]], [("y", "no-verdict"),
                                                                           ("z", "no-git-directory")])
        self.assertEqual(bc, [vx])
        c, _ = org.build(inp, entries, {0: vx, 1: b"not json"})
        self.assertEqual(c["counts"]["failed"], 2)

    def test_no_clock_network_or_licence_in_org_modules(self):
        bad = re.compile(r"^\s*(import|from)\s+(time|datetime|random|socket|urllib\.request|http|ssl|secrets|uuid)\b"
                         r"|^\s*from \. import .*\b(licence\w*|polar|gh)\b", re.M)
        src = read(os.path.join(ACTION, "wrapper", "org.py"))
        self.assertIsNone(bad.search(src))
        self.assertNotRegex(src, r"environ|getenv|licence_state")
        src = read(os.path.join(ACTION, "wrapper", "org_render.py"))
        self.assertIsNone(re.search(r"^\s*(import|from)\s+(time|datetime|random|socket|urllib|http|ssl|secrets)\b",
                                    src, re.M))
        self.assertNotRegex(src, r"environ|getenv")

    def test_i3_same_bytes_whatever_key_time_and_location(self):
        specs = {"demo": trees.DEMO, "codex": CODEX_NEVER, "e": EMPTY}
        inputs = {"repos": "demo\ncodex\ne\nnope\ndemo/", "max-repos": "2"}
        ws = org_ws(specs)
        ws2 = org_ws(specs)                                   # the same trees at another absolute path
        variants = [(ws, {}, False, {}), (ws, {"fail-on": "any", "on-error": "fail"}, True,
                                          {"TZ": "Pacific/Kiritimati"}),
                    (ws2, {"out-dir": "elsewhere/x"}, True, {"LANG": "C", "LC_ALL": "C", "TZ": "America/Adak"})]
        docs, reports = set(), set()
        for w, extra, key, env in variants:
            res = paid(w, dict(inputs, **extra), licence_key_given=key, extra_env=env)
            docs.add(read(res["outputs"]["org-path"], "rb"))
            d = os.path.dirname(res["outputs"]["org-path"])
            reports.add(tuple(read(os.path.join(d, "reports", n), "rb")
                              for n in sorted(os.listdir(os.path.join(d, "reports")))))
        self.assertEqual((len(docs), len(reports)), (1, 1))

    def test_i3_through_action_yml_licence_states(self):
        """action.yml with the licence steps (fake Polar on 127.0.0.1): org.json does not depend on the licence state
        or the key, and the key is verified once per run however many repositories there are."""
        ws = org_ws({"r%d" % i: (trees.DEMO if i % 2 else CODEX_NEVER) for i in range(4)})
        srv = H.server()
        expect = {"paid-org-a": 1, "paid-org-b": 1, "row2": 0, "row5-valid-grace": 1, "row9-transient": 3,
                  "notice": 1}
        seen, docs = set(), set()
        for name in expect:
            args = H.scenario(name)
            n0 = srv.count(args["licence_key"])
            rep = run_local.run(ws, PY, {"mode": "org", "repos": "r0\nr1\nr2\nr3"},
                                extra_env={"TZ": "Asia/Tokyo" if "row" in name else "UTC"}, **args)
            self.assertEqual(srv.count(args["licence_key"]) - n0, expect[name], name)
            self.assertEqual((rep["exit_code"], rep["outputs"]["gate"], rep["outputs"]["repo-count"]),
                             (0, "pass", "4"))
            seen.add(rep["outputs"]["licence-state"])
            docs.add(read(rep["outputs"]["org-path"], "rb"))
        self.assertEqual(seen, {"PAID_VERIFIED", "PAID_CACHED", "PAID_EXPIRY_GRACE", "PAID_UNVERIFIED"})
        self.assertEqual(len(docs), 1)

    def test_free_org_through_action_yml(self):
        ws = org_ws({"a": trees.DEMO})
        trees.write(ws, GIT, plant=False)
        rep = run_local.run(ws, PY, {"mode": "org", "repos": "a", "repos-file": "x", "max-repos": "7",
                                     "fail-on": "any"})
        self.assertEqual(rep["exit_code"], 0)
        self.assertEqual({k: v for k, v in rep["outputs"].items() if v}, {"licence-state": "FREE_NO_KEY"})
        msgs = " ".join(a["message"] for a in rep["annotations"])
        for needle in ("`mode: org` needs a paid licence; the free tier ran `scan` of the working tree",
                       "`repos` is ignored in the free tier", "`repos-file` is ignored in the free tier",
                       "`max-repos` is ignored in the free tier", "`fail-on` is ignored in the free tier"):
            self.assertIn(needle, msgs)

    def test_tier_mismatch_reports_nothing(self):
        """J-38 for org: a selection made for paid org, rendered when licence.json says free: an internal error, the
        run is free, and no org output is written."""
        ws = org_ws({"a": trees.DEMO})

        def hook(step, work):
            if step == "detect":
                with open(os.path.join(work, "licence.json"), "w") as fh:
                    json.dump(licence_state.free_no_key(), fh)
        res = harness.run(PY, ws, "paid", NAME, inputs={"mode": "org", "repos": "a", "out-dir": "o"},
                          after_step=hook)
        self.assertFalse(os.path.exists(os.path.join(ws, "o")))
        self.assertNotIn("org-path", res["outputs"])
        msgs = [a["message"] for a in res["annotations"]]
        self.assertTrue(any("the selection is for `mode: org` (paid) but the tier is free" in m for m in msgs), msgs)
        self.assertEqual(rc(res), 0)
        self.assertNotIn("IMPORTED", "".join(os.listdir(res["work"])) if os.path.isdir(res["work"]) else "")


# ------------------------------------------------------------------------------------------------ render units
def fake_verdict(name, n_findings):
    return json.dumps({"report_version": "1.0", "target": name, "tool_version": "0.1.0",
                       "summary": {"total_findings": n_findings, "findings_by_check": {"R2": n_findings} if n_findings
                                   else {}, "findings_by_severity": {"high": n_findings} if n_findings else {},
                                   "not_judgeable_count": 0},
                       "findings": [{"check": "R2", "severity": "high", "tool": "codex"}] * n_findings,
                       "not_judgeable": [], "repo_facts": {"version_controlled": True}, "tools": {}},
                      sort_keys=True).encode("utf-8")


def fake_doc(n_judged, n_failed=0):
    entries = [{"index": i, "name": "repo-%03d" % i, "source": "repos", "status": "judge"} for i in range(n_judged)]
    entries += [{"index": n_judged + i, "name": "bad-%05d" % i, "source": "repos-file", "status": "failed",
                 "reason": "no-git-directory"} for i in range(n_failed)]
    verdicts = {i: fake_verdict("repo-%03d" % i, i % 7) for i in range(n_judged)}
    return org.build({"repos": [], "repos_file": None, "repos_file_entries": [], "max_repos": 100}, entries,
                     verdicts)[0]


class RenderUnits(unittest.TestCase):
    def test_repo_list_cap_50(self):
        self.assertEqual(org_render.REPO_LIST_LIMIT, 50)
        for n, listed, rest in ((50, 50, None), (51, 50, "1 more repository is not listed here"),
                                (60, 50, "10 more repositories are not listed here")):
            text = org_render.body(fake_doc(n))
            rows = re.findall(r"^\| \d+ \| `repo-\d+` \|", text, re.M)
            self.assertEqual(len(rows), listed, n)
            if rest:
                self.assertIn(rest + " (all are in org.json).", text)
            else:
                self.assertNotIn("not listed here", text)
        # the listed rows are org.json's first 50, in its order
        d = fake_doc(60)
        text = org_render.body(d)
        self.assertEqual(re.findall(r"^\| \d+ \| `(repo-\d+)` \|", text, re.M), [r["name"] for r in d["repos"][:50]])

    def test_failed_listed_in_full_and_cut_only_over_the_size_limit(self):
        d = fake_doc(3, n_failed=500)
        text = org_render.fitted_body(d, render.SUMMARY_LIMIT)
        self.assertEqual(len(re.findall(r"^- `bad-\d+`", text, re.M)), 500)
        small = org_render.fitted_body(d, 20_000)
        self.assertLessEqual(len(small.encode("utf-8")), 20_000)
        n = len(re.findall(r"^- `bad-\d+`", small, re.M))
        self.assertGreaterEqual(n, render.LIST_FLOOR)
        self.assertIn("%d more are not listed here, to stay under GitHub's summary size limit" % (500 - n), small)
        self.assertIn("### Failed (500)", small)
        self.assertIn("### Totals", small)

    def test_totals_always_present(self):
        d = fake_doc(0)
        text = org_render.body(d)
        self.assertIn("### Totals", text)
        self.assertIn("### Repositories (0 judged)\n\nNone.", text)


# ------------------------------------------------------------------------------------------------ the org gate
# Build-5 follow-up (owner decision 2026-11-29; design §5.2; RG BR-35 - BR-38).
def gate_ws():
    """codex: one R3 high; empty: one R4 medium; demo: every class (R1-R6, high) but over the limit (max-repos 2);
    `nope` failed, `codex/` a duplicate. repos[]: codex (row 0), empty (row 1) - one finding each, tie by name."""
    return org_ws({"codex": CODEX_NEVER, "empty": EMPTY, "demo": trees.DEMO})


GATE_REPOS = {"repos": lines("codex", "nope", "empty", "codex/", "demo"), "max-repos": "2", "out-dir": "o"}

# (fail-on, fail-on-severity) -> (exit code, gate output, names of the repositories that hit, in repos[] order)
GATE_MATRIX = [
    (("", ""), (0, "pass", [])),                       # default none
    (("none", ""), (0, "pass", [])),
    (("NONE", "high"), (0, "pass", [])),
    (("any", ""), (1, "fail", ["codex", "empty"])),    # both hit
    (("any", "high"), (1, "fail", ["codex"])),         # one of two hits: still exit 1
    (("any", "info"), (1, "fail", ["codex", "empty"])),
    (("R3", ""), (1, "fail", ["codex"])),
    (("r3", "medium"), (1, "fail", ["codex"])),        # same words as scan: case-insensitive
    (("R4", ""), (1, "fail", ["empty"])),
    (("R4", "high"), (0, "pass", [])),                 # empty's R4 is medium; demo's R4 high is over the limit
    (("R3 R4", ""), (1, "fail", ["codex", "empty"])),
    (("R1", "info"), (0, "pass", [])),                 # only demo (over the limit) has R1
    (("R5,R6", "info"), (0, "pass", [])),              # only demo
]


class OrgGateUnits(unittest.TestCase):
    def test_org_hits_any_one_repository(self):
        s, _ = gate.settings("R2", "")
        vs = [json.loads(fake_verdict("a", 2)), json.loads(fake_verdict("b", 0)), json.loads(fake_verdict("c", 1))]
        repos = [{"name": "a"}, {"name": "b"}, {"name": "c"}]
        self.assertEqual(gate.org_hits(repos, vs, s), [{"row": 0, "name": "a", "hits": 2, "findings": 2},
                                                       {"row": 2, "name": "c", "hits": 1, "findings": 1}])
        self.assertEqual(gate.org_hits(repos[1:2], vs[1:2], s), [])
        self.assertEqual(gate.org_hits(repos, vs, gate.settings("none", "")[0]), [])
        self.assertEqual(gate.org_hits(repos, vs, None), [])
        self.assertEqual(gate.org_hits([], [], s), [])
        # one repository out of many is enough for exit 1
        sel = {"input_errors": [], "on_error": "warn"}
        self.assertEqual(gate.exit_code("paid", sel, [], len(gate.org_hits(repos[:2], vs[:2], s))), 1)
        self.assertEqual(gate.exit_code("paid", sel, [], len(gate.org_hits(repos[1:2], vs[1:2], s))), 0)

    def test_select_parses_the_scan_words(self):
        ws = org_ws({"a": EMPTY})
        for fo, sev in (("any", ""), ("R3,r4", "high"), ("none", "info"), ("", "")):
            sel = selection.select("paid", ws, {"mode": "org", "repos": "a", "fail_on": fo, "fail_on_severity": sev},
                                   NAME)
            self.assertEqual(sel["gate"], gate.settings(fo, sev)[0], (fo, sev))
            self.assertEqual(sel["input_errors"], [])
        # free org: still scan, the gate inputs ignored with the free-tier warning (unchanged)
        sel = selection.select("free", ws, {"mode": "org", "repos": "a", "fail_on": "bogus!"}, NAME)
        self.assertEqual((sel["mode"], sel["gate"], sel["input_errors"]), ("scan", None, []))
        self.assertIn("`fail-on` is ignored in the free tier (the free tier has no gate)", sel["warnings"])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class OrgGate(unittest.TestCase):
    def test_exit_code_matrix_and_org_json_unchanged(self):
        """Every (fail-on, fail-on-severity) of GATE_MATRIX: exit code, `gate`, the repositories named in the
        summary; and org.json / reports/ are one byte string across all of them (I-3: no gate setting or result)."""
        ws = gate_ws()
        docs, reports = set(), set()
        for (fo, sev), (code, out, names) in GATE_MATRIX:
            res = paid(ws, dict(GATE_REPOS, **{"fail-on": fo, "fail-on-severity": sev}))
            self.assertEqual((rc(res), res["outputs"]["gate"]), (code, out), (fo, sev))
            d = odoc(res)
            self.assertEqual([r["name"] for r in d["repos"]], ["codex", "empty"])
            self.assertEqual(d["counts"], {"requested": 5, "judged": 2, "failed": 1, "duplicates": 1,
                                           "skipped_over_limit": 1})
            named = re.findall(r"^- `([^`]+)` \(row \d+, `reports/\d+\.json`\): \d+ of \d+ finding\(s\) hit the gate$",
                               res["summary"], re.M)
            self.assertEqual(named, names, (fo, sev))
            self.assertIn("→ **%s**: %d of 2 judged repositories hit" % (out, len(names)), res["summary"])
            self.assertIn("Entries that were not judged (failed 1, duplicates 1, over the limit 1) are not counted by "
                          "the gate.", res["summary"])
            # J-83 unchanged: no annotations of findings in org, also when the gate fails
            self.assertEqual(B1.finding_anns(res), [])
            self.assertEqual([a for a in res["annotations"] if a["level"] == "error"], [])
            self.assertEqual((res["outputs"]["sarif-path"], res["outputs"]["junit-path"]), ("", ""))
            docs.add(read(res["outputs"]["org-path"], "rb"))
            rd = os.path.join(ws, "o", "reports")
            reports.add(tuple(read(os.path.join(rd, n), "rb") for n in sorted(os.listdir(rd))))
        self.assertEqual((len(docs), len(reports)), (1, 1))
        text = docs.pop().decode("utf-8")
        for needle in ("fail_on", "fail-on", "severity_given", "gate", "\"pass\"", "\"fail\""):
            self.assertNotIn(needle, text)

    def test_summary_names_the_repositories_that_hit(self):
        res = paid(gate_ws(), dict(GATE_REPOS, **{"fail-on": "R3"}))
        s = res["summary"]
        self.assertIn("`fail-on: R3`: findings of R3 of severity medium or higher → **fail**: 1 of 2 judged "
                      "repositories hits the gate (1 finding(s) in all). Exit code 1.\n"
                      "- `codex` (row 0, `reports/0.json`): 1 of 1 finding(s) hit the gate\n", s)
        self.assertNotIn("- `empty` (row", s)
        self.assertNotIn("- `demo` (row", s)
        res = paid(gate_ws(), dict(GATE_REPOS, **{"fail-on": "any"}))
        self.assertIn("`fail-on: any`: any finding, every severity (as `--strict`) → **fail**: 2 of 2 judged "
                      "repositories hit the gate (2 finding(s) in all). Exit code 1.\n"
                      "- `codex` (row 0, `reports/0.json`): 1 of 1 finding(s) hit the gate\n"
                      "- `empty` (row 1, `reports/1.json`): 1 of 1 finding(s) hit the gate\n", res["summary"])
        # the summary's count is the hits, not all findings (severity narrows them)
        ws = org_ws({"demo": trees.DEMO})
        res = paid(ws, {"repos": "demo", "fail-on": "R6", "fail-on-severity": "high"})
        self.assertIn("- `demo` (row 0, `reports/0.json`): 3 of 16 finding(s) hit the gate", res["summary"])
        self.assertIn("1 of 1 judged repository hits the gate (3 finding(s) in all)", res["summary"])
        self.assertNotIn("Entries that were not judged", res["summary"])

    def test_failed_and_no_verdict_repositories_are_not_counted(self):
        """RG A-1 (2026-12-20) changed the first half: a repository whose detector run gives no verdict is `failed`
        (`no-verdict`) and now counts against the gate (before: it never hit, whatever on-error said: (0, "pass")).
        Failed entries for other reasons are still not counted."""
        for on_error, want in (("warn", 1), ("fail", 2)):
            ws = gate_ws()
            res = paid(ws, dict(GATE_REPOS, **{"fail-on": "R3", "on-error": on_error}), after_step=drop({"codex"}))
            self.assertEqual((rc(res), res["outputs"]["gate"]), (want, "fail"), on_error)
            d = odoc(res)
            self.assertEqual([(x["name"], x["reason"]) for x in d["failed"]], [("codex", "no-verdict"),
                                                                                ("nope", "not-a-directory")])
            self.assertIn("0 of 1 judged repository hit the gate (0 finding(s) in all); 1 repository with no verdict "
                          "counts against it", res["summary"])
            self.assertIn("- `codex` (entry 1, repos): no verdict, counted as a hit", res["summary"])
            self.assertIn("The other entries that were not judged (failed 1, duplicates 1, over the limit 1) are not "
                          "counted by the gate.", res["summary"])
        # every entry failed: nothing to gate, pass (fail-on any)
        ws = org_ws({"a": EMPTY})
        res = paid(ws, {"repos": "nope\nalso-nope", "fail-on": "any"})
        self.assertEqual((rc(res), res["outputs"]["gate"], res["outputs"]["repo-count"]), (0, "pass", "0"))

    def test_invalid_gate_values_are_input_errors(self):
        ws = gate_ws()
        os.makedirs(os.path.join(ws, "o"))
        for inp, needle in (({"fail-on": "escalation"}, "`fail-on` 'escalation' is not `none`, `any` or a list of "
                                                         "classes R1-R6"),
                            ({"fail-on": "bogus!"}, "`fail-on` 'bogus!' is not"),
                            ({"fail-on": "any,R1"}, "`fail-on` 'any,R1' is not"),
                            ({"fail-on": "R7"}, "`fail-on` 'R7' is not"),
                            ({"fail-on": "any", "fail-on-severity": "low"},
                             "`fail-on-severity` 'low' is not one of high, medium, info")):
            res = paid(ws, dict(GATE_REPOS, **inp))
            self.assertEqual((rc(res), res["outputs"]["gate"]), (2, "error"), inp)
            msgs = [a["message"] for a in res["annotations"] if a["props"].get("title") == "RepoGrant input error"]
            self.assertTrue(any(needle in m and m.endswith("; nothing was checked") for m in msgs), (inp, msgs))
            self.assertEqual(res["outputs"]["org-path"], "")
            self.assertFalse(os.path.exists(os.path.join(ws, "o", "org.json")))
            self.assertIn("Not evaluated: input error (nothing was checked). Exit code 2.", res["summary"])

    def test_free_org_is_unchanged(self):
        ws = org_ws({"a": CODEX_NEVER})
        trees.write(ws, GIT, plant=False)
        for fo in ("any", "R3", "bogus!"):
            res = harness.run(PY, ws, "free", NAME, inputs={"mode": "org", "repos": "a", "fail-on": fo})
            self.assertEqual(rc(res), 0, fo)
            self.assertNotIn("gate", res["outputs"])
            msgs = [a["message"] for a in res["annotations"]]
            self.assertIn("`mode: org` needs a paid licence; the free tier ran `scan` of the working tree", msgs)
            self.assertIn("`fail-on` is ignored in the free tier (the free tier has no gate)", msgs)

    def test_through_action_yml(self):
        """The whole action.yml with the fake Polar: exit 1 when one repository hits, and org.json the same bytes as
        with no gate."""
        ws = gate_ws()
        got = {}
        for fo in ("", "R3", "R1"):
            rep = run_local.run(ws, PY, dict(GATE_REPOS, **{"mode": "org", "fail-on": fo}),
                                **H.scenario("paid-org-a"))
            got[fo] = (rep["exit_code"], rep["outputs"]["gate"], read(rep["outputs"]["org-path"], "rb"))
        self.assertEqual([got[k][:2] for k in ("", "R3", "R1")], [(0, "pass"), (1, "fail"), (0, "pass")])
        self.assertEqual(len({v[2] for v in got.values()}), 1)


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Measured(unittest.TestCase):
    def test_default_limit_with_101_repositories(self):
        """101 small clones: the default max-repos judges 100 and records 1 as skipped_over_limit. The wall time is
        recorded (one machine, one run; not a benchmark)."""
        ws = org_ws({"r%03d" % i: (CODEX_NEVER if i % 3 == 0 else EMPTY) for i in range(101)})
        t0 = time.monotonic()
        res = paid(ws, {"repos": "\n".join("r%03d" % i for i in range(101))})
        MEASURED["org_101_entries_seconds"] = round(time.monotonic() - t0, 1)
        d = odoc(res)
        self.assertEqual(d["counts"], {"requested": 101, "judged": 100, "failed": 0, "duplicates": 0,
                                       "skipped_over_limit": 1})
        self.assertEqual(d["skipped_over_limit"][0]["name"], "r100")
        self.assertEqual(rc(res), 0)


if __name__ == "__main__":
    unittest.main()
