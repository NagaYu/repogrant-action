"""Build 1 tests (BUSINESS-PHASE2-1.md): T-1 (bundle, manifest, the vendored detector runs) and T-2 (select / render,
free and paid, scan only), with the first checks of I-1, I-2 and I-3.

  python3.12 -m unittest discover -s action/tests -v

The wrapper is run with python3.12 (R-1). The reference CLI ("the published CLI") is the published detector's 16
files, taken from ../export/repogrant/repogrant/ only after checking that each one has the git blob SHA that
vendor/MANIFEST.json records for main 2da116d, copied to a temporary directory and run there as
`python3 -m repogrant check <tree> --name <name>`.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
PROJECT = os.path.dirname(ACTION)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import harness  # noqa: E402
import trees  # noqa: E402
from wrapper import __main__ as entry  # noqa: E402
from wrapper import detect, gh, render, selection, vendor_check  # noqa: E402

PY = shutil.which("python3.12")
VENDOR = os.path.join(ACTION, "vendor")
EXPORT_DETECTOR = os.path.join(PROJECT, "export", "repogrant", "repogrant")
COMMIT = "2da116dc38c34f51ba5231b4ab1f9c7733c70f25"
TREE = "1f4502103aa1196fe939f8a0000a20143c743dd8"
LICENSE_BLOB = "4086497c494bb42850bc89fdc68c458abeb0c606"
SEMANTICS_BLOB = "8b7ff8e339fa6340556e7d923d0aae8fe50b78f6"
NAME = "acme/demo"
TEMPS = []

# Files outside action/ that some tests compare against. They stay in the development repository and are not part of
# the Action repository, so when action/ is tested on its own those tests are skipped with one of these reasons
# (BR-59; before, one of them failed with an error and the others gave a terse reason).
OUTSIDE = "needs %s from the development repository (outside action/, not part of the Action repository)"
NEEDS_EXPORT = OUTSIDE % "export/ (the published CLI, I-1's reference)"
NEEDS_EXPORT_README = OUTSIDE % "export/README.md (the published README, the source of the SARIF rule texts)"
NEEDS_FLAGBOUND = OUTSIDE % "../FlagBound/action (FlagParity's code, compared but for the names)"
NEEDS_DESIGN = OUTSIDE % "BUSINESS-PHASE1-DESIGN.md (the design's §4.3 table)"


def tmp(prefix):
    d = tempfile.mkdtemp(prefix=prefix)
    TEMPS.append(d)
    return d


def tearDownModule():
    for d in TEMPS:
        shutil.rmtree(d, ignore_errors=True)


def manifest():
    return vendor_check.load(VENDOR)


def git_tree_sha(entries):
    """git's tree object id for {name: (mode, sha-or-subtree-dict)} (the format of `git mktree`)."""
    items = []
    for name, val in entries.items():
        if isinstance(val, dict):
            items.append((name + "/", b"40000 " + name.encode() + b"\0" + bytes.fromhex(git_tree_sha(val))))
        else:
            items.append((name, b"100644 " + name.encode() + b"\0" + bytes.fromhex(val)))
    body = b"".join(x for _, x in sorted(items, key=lambda i: i[0]))
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()


_REF = {}


def reference_cli_dir():
    """A temporary copy of the published detector (see the module docstring), or None if export/ is absent."""
    if "dir" in _REF:
        return _REF["dir"]
    if not os.path.isdir(EXPORT_DETECTOR):
        _REF["dir"] = None
        return None
    d = tmp("rg-ref-cli-")
    for f in manifest()["files"]:
        if not f["path"].startswith("repogrant/"):
            continue
        src = os.path.join(EXPORT_DETECTOR, *f["path"].split("/")[1:])
        with open(src, "rb") as fh:
            data = fh.read()
        if vendor_check.blob_sha1(data) != f["git_blob_sha1"]:
            raise AssertionError("export/ differs from main %s: %s" % (COMMIT[:7], f["path"]))
        dest = os.path.join(d, *f["path"].split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
    _REF["dir"] = d
    return d


def workspace(spec, plant=True):
    return trees.write(tmp("rg-ws-"), spec, plant=plant)


def finding_anns(res):
    return [a for a in res["annotations"] if a["props"].get("title", "").startswith("RepoGrant R")]


def ops_anns(res):
    return [a for a in res["annotations"] if not a["props"].get("title", "").startswith("RepoGrant R")]


def body_of(summary):
    i = summary.find("Verdict report_version")
    return summary[i:] if i >= 0 else None


def all_files(root):
    out = []
    for d, _dirs, names in os.walk(root):
        out += [os.path.join(d, n) for n in names]
    return out


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class T1Bundle(unittest.TestCase):
    def test_vendor_matches_manifest(self):
        self.assertEqual(vendor_check.check(VENDOR), [])

    def test_manifest_is_main_2da116d(self):
        m = manifest()
        self.assertEqual(m["source"], {"repository": "NagaYu/repogrant", "commit": COMMIT,
                                       "detector_dir": "repogrant/repogrant", "detector_tree": TREE})
        paths = [f["path"] for f in m["files"]]
        self.assertEqual(len(paths), 18)
        self.assertEqual(len([p for p in paths if p.startswith("repogrant/")]), 16)
        blobs = {f["path"]: f["git_blob_sha1"] for f in m["files"]}
        self.assertEqual(blobs["LICENSE"], LICENSE_BLOB)
        self.assertEqual(blobs["SEMANTICS.md"], SEMANTICS_BLOB)
        # the 16 detector blobs rebuild exactly the tree object of repogrant/repogrant/ at main 2da116d
        tree = {}
        for f in m["files"]:
            if f["path"].startswith("repogrant/"):
                parts = f["path"].split("/")[1:]
                node = tree
                for p in parts[:-1]:
                    node = node.setdefault(p, {})
                node[parts[-1]] = f["git_blob_sha1"]
                self.assertEqual(f["source_path"], "repogrant/" + f["path"])
        self.assertEqual(git_tree_sha(tree), TREE)

    def test_tampering_is_detected(self):
        d = tmp("rg-tamper-")
        shutil.copytree(VENDOR, os.path.join(d, "vendor"), ignore=shutil.ignore_patterns("__pycache__"))
        v = os.path.join(d, "vendor")
        self.assertEqual(vendor_check.check(v), [])
        with open(os.path.join(v, "repogrant", "cli.py"), "ab") as fh:
            fh.write(b"\n")
        with open(os.path.join(v, "repogrant", "extra.py"), "w") as fh:
            fh.write("x = 1\n")
        probs = vendor_check.check(v)
        self.assertIn("git blob differs: repogrant/cli.py", probs)
        self.assertIn("not in manifest: repogrant/extra.py", probs)

    def test_tampered_vendor_does_not_run_detector(self):
        d = tmp("rg-tamper-action-")
        shutil.copytree(ACTION, os.path.join(d, "action"), ignore=shutil.ignore_patterns("__pycache__", "tests"))
        a = os.path.join(d, "action")
        with open(os.path.join(a, "vendor", "repogrant", "report.py"), "ab") as fh:
            fh.write(b"# changed\n")
        ws = workspace(trees.DEMO)
        for tier in ("free", "paid"):
            res = harness.run(PY, ws, tier, NAME, action_dir=a)
            self.assertTrue(all(s["rc"] == 0 for s in res["steps"].values()))
            self.assertEqual(finding_anns(res), [])
            self.assertTrue(any("vendor/MANIFEST.json" in x["message"] for x in ops_anns(res)))
            self.assertIn("No verdict was produced", res["summary"])

    def test_vendored_cli_runs_and_matches_published_cli(self):
        ref = reference_cli_dir()
        if ref is None:
            self.skipTest(NEEDS_EXPORT)
        for spec in (trees.DEMO, trees.QUIET, trees.HOSTILE):
            ws = workspace(spec)
            p = subprocess.run([PY, "-E", "-s", "-m", "repogrant", "check", ws, "--name", NAME], cwd=VENDOR,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 0, p.stderr)
            rc, want = harness.cli(PY, ref, ws, NAME)
            self.assertEqual(rc, 0)
            self.assertEqual(p.stdout, want)
            self.assertEqual(trees.imported_markers(ws), [])

    def test_detector_has_no_clock_network_or_randomness(self):
        bad = re.compile(r"^\s*(import|from)\s+(time|datetime|random|socket|urllib|http|ssl|secrets|uuid)\b", re.M)
        for f in all_files(os.path.join(VENDOR, "repogrant")):
            if f.endswith(".py"):
                with open(f, encoding="utf-8") as fh:
                    self.assertIsNone(bad.search(fh.read()), f)


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class T2Free(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = workspace(trees.DEMO)
        cls.rt = tmp("rg-rt-free-")
        cls.res = harness.run(PY, cls.ws, "free", NAME, runner_temp=cls.rt,
                              inputs={"fail-on": "any", "out-dir": "out", "on-error": "fail"})

    def test_exit_codes_zero(self):
        self.assertEqual([s["rc"] for s in self.res["steps"].values()], [0] * 5)

    def test_ten_warning_annotations_in_verdict_order(self):
        anns = finding_anns(self.res)
        self.assertEqual(len(anns), 10)
        self.assertEqual({a["level"] for a in self.res["annotations"]}, {"warning"})
        ref = reference_cli_dir()
        if ref:
            _rc, data = harness.cli(PY, ref, self.ws, NAME)
            report = json.loads(data)
            self.assertGreater(len(report["findings"]), 10)
            want = ["RepoGrant %s (%s)" % (f["check"], f["severity"]) for f in report["findings"][:10]]
            self.assertEqual([a["props"]["title"] for a in anns], want)
            self.assertIn("10 of %d finding(s) are annotated" % len(report["findings"]), self.res["summary"])

    def test_summary_lists_everything(self):
        s = self.res["summary"]
        self.assertIn("**Free tier.**", s)
        for label in ("Claude Code", "OpenAI Codex CLI", "GitHub Copilot", "Cursor", "Gemini CLI"):
            self.assertIn("#### %s" % label, s)
        self.assertEqual(s.count("| Dimension | Level | Consent required | Source |"), 5)
        for dim in ("command\\_execution", "filesystem\\_read", "filesystem\\_write", "network\\_egress",
                    "secret\\_reach", "auto\\_approval"):
            self.assertEqual(len(re.findall(r"^\| " + re.escape(dim) + r" \|", s, re.M)), 5, dim)
        m = re.search(r"### Findings \((\d+)\)", s)
        n = int(m.group(1))
        self.assertGreater(n, 10)
        for i in range(1, n + 1):
            self.assertIn("\n%d. **R" % i, s)
        for c in ("R1", "R2", "R3", "R4", "R5", "R6"):
            self.assertIn("**%s**" % c, s)
        self.assertRegex(s, r"### Not judgeable \(\d+\)")

    def test_no_machine_readable_output(self):
        self.assertEqual(self.res["outputs"], {})
        self.assertFalse(self.res["work_exists_after"])
        self.assertEqual(all_files(self.rt), [])
        self.assertFalse(os.path.exists(os.path.join(self.ws, "out")))
        snap = self.res["work_snapshot"]
        self.assertNotIn("report.json", snap)

    def test_ignored_inputs_are_warned(self):
        msgs = [a["message"] for a in ops_anns(self.res)]
        for n in ("fail-on", "out-dir", "on-error"):
            self.assertTrue(any(m.startswith("`%s` is ignored in the free tier" % n) for m in msgs), n)

    def test_input_tree_never_imported(self):
        self.assertEqual(trees.imported_markers(self.ws), [])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class T2Paid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = workspace(trees.DEMO)
        cls.rt = tmp("rg-rt-paid-")
        cls.res = harness.run(PY, cls.ws, "paid", NAME, runner_temp=cls.rt, inputs={"out-dir": "rg-out"})

    def test_exit_codes_zero(self):
        self.assertEqual([s["rc"] for s in self.res["steps"].values()], [0] * 5)

    def test_all_findings_annotated_as_warning(self):
        anns = finding_anns(self.res)
        n = int(self.res["outputs"]["finding-count"])
        self.assertGreater(n, 10)
        self.assertEqual(len(anns), n)
        self.assertEqual({a["level"] for a in anns}, {"warning"})
        self.assertIn("All %d finding(s) are annotated." % n, self.res["summary"])

    def test_report_in_out_dir_is_byte_identical_to_cli(self):  # I-1
        path = self.res["outputs"]["report-path"]
        self.assertEqual(path, os.path.join(self.ws, "rg-out", "report.json"))
        with open(path, "rb") as fh:
            got = fh.read()
        ref = reference_cli_dir()
        if ref is None:
            self.skipTest(NEEDS_EXPORT)
        _rc, want = harness.cli(PY, ref, self.ws, NAME)
        self.assertEqual(got, want)
        self.assertNotIn(b"licen", got.lower())  # I-2

    def test_default_out_dir_is_runner_temp(self):
        rt = tmp("rg-rt-paid2-")
        res = harness.run(PY, workspace(trees.QUIET), "paid", NAME, runner_temp=rt)
        self.assertEqual(res["outputs"]["report-path"], os.path.join(rt, "repogrant-out", "report.json"))
        self.assertTrue(os.path.isfile(res["outputs"]["report-path"]))
        self.assertFalse(res["work_exists_after"])


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Invariants(unittest.TestCase):
    def test_i1_verdict_bytes_do_not_depend_on_tier_key_or_runner(self):
        ref = reference_cli_dir()
        if ref is None:
            self.skipTest(NEEDS_EXPORT)
        ws = workspace(trees.DEMO)
        _rc, want = harness.cli(PY, ref, ws, NAME)
        runs = [("free", False, {}), ("paid", False, {}), ("free", True, {}), ("paid", True, {}),
                ("paid", True, {"TZ": "Pacific/Kiritimati", "LANG": "C", "LC_ALL": "C"}),
                ("free", False, {"PYTHONPATH": ws, "PYTHONHOME": "/nonexistent", "TZ": "America/Adak"})]
        for tier, key, extra in runs:
            res = harness.run(PY, ws, tier, NAME, licence_key_given=key, stop_after="detect", extra_env=extra)
            with open(os.path.join(res["work"], "report.json"), "rb") as fh:
                self.assertEqual(fh.read(), want, (tier, key, extra))
            shutil.rmtree(res["work"], ignore_errors=True)
        self.assertEqual(trees.imported_markers(ws), [])

    def test_i3_summary_body_is_the_same_in_both_tiers(self):
        ws = workspace(trees.DEMO)
        free = harness.run(PY, ws, "free", NAME)
        paid = harness.run(PY, ws, "paid", NAME)
        self.assertIsNotNone(body_of(free["summary"]))
        self.assertEqual(body_of(free["summary"]), body_of(paid["summary"]))
        # and the annotations of the free tier are the first 10 of the paid tier's, with the same text
        self.assertEqual(finding_anns(free), finding_anns(paid)[:10])

    def test_i3_render_is_a_function_of_the_verdict(self):
        ref = reference_cli_dir()
        if ref is None:
            self.skipTest(NEEDS_EXPORT)
        _rc, data = harness.cli(PY, ref, workspace(trees.DEMO), NAME)
        report = json.loads(data)
        self.assertEqual(render.body(report), render.body(json.loads(data)))
        self.assertEqual(render.annotations(report, "paid", "x"), render.annotations(json.loads(data), "paid", "x"))


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Select(unittest.TestCase):
    def test_diff_and_org_fall_back_to_scan(self):
        # build 4 (T-6): paid `mode: diff` is implemented (tests/test_build4.py); build 5 (T-7): paid `mode: org` too
        # (tests/test_build5.py). Only the free tier still falls back (RG J-81).
        ws = workspace(trees.DEMO)
        for tier, modes in (("free", ("diff", "org", "DIFF", "ORG")),):
            for mode in modes:
                res = harness.run(PY, ws, tier, NAME, inputs={"mode": mode, "base-path": "b", "repos": "x"})
                self.assertEqual([s["rc"] for s in res["steps"].values()], [0] * 5)
                self.assertGreater(len(finding_anns(res)), 0)
                msgs = " ".join(a["message"] for a in ops_anns(res))
                self.assertIn("ran `scan`", msgs)
                self.assertIn("`base-path` is ignored", msgs)

    def test_unknown_mode(self):
        ws = workspace(trees.DEMO)
        free = harness.run(PY, ws, "free", NAME, inputs={"mode": "everything"})
        self.assertEqual(len(finding_anns(free)), 10)
        paid = harness.run(PY, ws, "paid", NAME, inputs={"mode": "everything"})
        self.assertEqual(finding_anns(paid), [])
        self.assertTrue(any(a["props"]["title"] == "RepoGrant input error" for a in ops_anns(paid)))
        # build 2 (J-4 resolved): a paid input error exits 2 from render; every other step exits 0
        self.assertEqual([s["rc"] for s in paid["steps"].values()], [0, 0, 0, 2, 0])
        self.assertEqual(paid["outputs"].get("report-path"), "")

    def test_path_subdirectory(self):
        ws = tmp("rg-ws-sub-")
        trees.write(os.path.join(ws, "pkg"), {k: v for k, v in trees.DEMO.items() if not k.startswith(".git/")})
        trees.write(os.path.join(ws, "other"), trees.DEMO)
        res = harness.run(PY, ws, "paid", NAME, inputs={"path": "pkg"})
        anns = finding_anns(res)
        files = {a["props"].get("file") for a in anns} - {None}
        self.assertTrue(files)
        self.assertTrue(all(f.startswith("pkg/") for f in files), files)
        self.assertTrue(any("no `.git` directory" in a["message"] for a in ops_anns(res)))
        ref = reference_cli_dir()
        if ref:
            _rc, want = harness.cli(PY, ref, os.path.join(ws, "pkg"), NAME)
            with open(res["outputs"]["report-path"], "rb") as fh:
                self.assertEqual(fh.read(), want)

    def test_bad_paths_check_nothing(self):
        ws = workspace(trees.DEMO)
        outside = tmp("rg-outside-")
        os.symlink(outside, os.path.join(ws, "link-out"))
        with open(os.path.join(ws, "file.txt"), "w") as fh:
            fh.write("x")
        for p in ("../", outside, "link-out", "file.txt", "missing"):
            for tier in ("free", "paid"):
                res = harness.run(PY, ws, tier, NAME, inputs={"path": p})
                self.assertEqual(finding_anns(res), [], (p, tier))
                # build 2: a paid input error exits 2 from render (BUSINESS-PHASE2-2.md J-4); free stays 0
                self.assertEqual([s["rc"] for s in res["steps"].values()],
                                 [0, 0, 0, 2, 0] if tier == "paid" else [0] * 5)
                self.assertTrue(any("nothing was checked" in a["message"] for a in ops_anns(res)), (p, tier))

    def test_symlink_inside_workspace_is_followed(self):
        ws = workspace(trees.DEMO)
        os.symlink(os.path.join(ws, "src"), os.path.join(ws, "src-link"))
        sel = selection.select("free", ws, {"path": "src-link"}, NAME)
        self.assertEqual(sel["tree"], os.path.join(os.path.realpath(ws), "src"))
        self.assertEqual(sel["tree_rel"], "src")

    def test_licence_key_given_is_reported_not_used(self):
        # build 3 (J-43): the key reaches licence-prep and licence only; select, detect and render ignore a key in
        # their environment (the build-1 warning "not verified by this build" is gone with the licence step)
        res = harness.run(PY, workspace(trees.DEMO), "free", NAME, licence_key_given=True)
        self.assertEqual(len(finding_anns(res)), 10)
        self.assertFalse(any("licence" in a["message"] for a in ops_anns(res)))
        self.assertNotIn(harness.DUMMY_KEY, json.dumps(res))

    def test_detector_failure_is_reported(self):
        out = os.path.join(tmp("rg-out-"), "r.json")
        ok, msg = detect.run(VENDOR, os.path.join(tmp("rg-x-"), "missing"), NAME, out, python=PY)
        self.assertFalse(ok)
        self.assertIn("detector exited with 2", msg)
        self.assertFalse(os.path.exists(out))


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Entry(unittest.TestCase):
    """The tier is an explicit argument of select and render, and nothing else sets it."""

    def call(self, *argv, env=None):
        e = {k: v for k, v in os.environ.items() if not k.startswith("RG_")}
        e.update(env or {})
        return subprocess.run([PY, "-E", "-s", "-X", "utf8", "-m", "wrapper"] + list(argv), cwd=ACTION, env=e,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode

    def test_usage(self):
        w = tmp("rg-w-")
        self.assertEqual(self.call("select", "--work", w), 2)
        self.assertEqual(self.call("select", "--work", w, "--tier", "gold"), 2)
        self.assertEqual(self.call("render", "--work", w, "--tier"), 2)
        self.assertEqual(self.call("detect", "--work", w, "--tier", "paid"), 2)
        self.assertEqual(self.call("init", "--work", w, "--tier", "free"), 2)
        self.assertEqual(self.call("bogus", "--work", w), 2)
        self.assertIsNone(entry.parse(["select", "--work", "", "--tier", "free"]))

    def test_environment_cannot_set_the_tier(self):
        env = {"RG_TIER": "paid", "REPOGRANT_TIER": "paid", "TIER": "paid", "RG_MODE_TIER": "paid",
               "REPOGRANT_TEST_LICENCE_STATE": "PAID_VERIFIED", "RG_LICENCE_STATE": "PAID_VERIFIED"}
        res = harness.run(PY, workspace(trees.DEMO), "free", NAME, extra_env=env)
        self.assertEqual(len(finding_anns(res)), 10)
        self.assertIn("**Free tier.**", res["summary"])
        self.assertEqual(res["outputs"], {})

    def test_no_environment_read_of_a_tier(self):
        for f in all_files(os.path.join(ACTION, "wrapper")):
            if f.endswith(".py"):
                with open(f, encoding="utf-8") as fh:
                    src = fh.read()
                self.assertNotRegex(src, r"environ[^\n]*(TIER|LICENCE_STATE|PAID)", f)
                self.assertNotRegex(src, r"env\.get\(\"RG_(TIER|LICENCE_STATE)", f)

    def test_python_version_mismatch_is_a_warning(self):
        py311 = shutil.which("python3.11")
        if not py311:
            self.skipTest("python3.11 not present")
        res = harness.run(py311, workspace(trees.DEMO), "free", NAME)
        self.assertTrue(any("not the pinned 3.12" in a["message"] for a in ops_anns(res)))
        self.assertEqual(len(finding_anns(res)), 10)


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Escaping(unittest.TestCase):
    def test_hostile_strings(self):
        ws = workspace(trees.HOSTILE)
        res = harness.run(PY, ws, "paid", NAME)
        render_out = res["steps"]["render"]["stdout"]
        lines = [x for x in render_out.splitlines() if x]
        self.assertTrue(all(x.startswith("::warning ") for x in lines), lines)
        n = int(res["outputs"]["finding-count"])
        self.assertEqual(len(finding_anns(res)), n)
        joined = "\n".join(a["message"] for a in finding_anns(res))
        self.assertIn("c|url<b>::error::x", joined)                  # carried as text, not as a command
        self.assertIn("ev|il::error::x\nname", joined)              # a line break survives as data
        s = res["summary"]
        self.assertNotIn("<script>", s)
        self.assertIn("&lt;script&gt;", s)
        self.assertIn("echo ::error file=x::pwned %0A::warning::injected next &lt;script&gt;", s)  # hook excerpt
        self.assertIn("\\`x\\` \\[l\\](http://e.x) \\$y \\*z\\* \\~w\\~ \\#h", s)
        for line in s.splitlines():
            if line.startswith("|"):
                # tool tables have 4 columns, the not-judgeable table 3: hostile text never adds a cell
                self.assertIn(len(re.findall(r"(?<!\\)\|", line)), (4, 5), line)
        self.assertEqual(trees.imported_markers(ws), [])

    def test_md_and_code(self):
        self.assertEqual(gh.md("a|b`c<d>\n#e"), "a\\|b\\`c&lt;d&gt; \\#e")
        self.assertEqual(gh.code("network_egress"), "`network_egress`")
        self.assertEqual(gh.code("a|b"), "a\\|b")


class SummarySize(unittest.TestCase):
    def big_report(self, n, detail_len):
        f = {"check": "R2", "class": "preapproval-overreach", "severity": "high", "tool": "claude_code",
             "dimension": "command_execution", "title": "t", "detail": "d" * detail_len,
             "evidence": [{"file": ".claude/settings.json", "locator": "permissions.allow[0]", "excerpt": "e" * 200}]}
        return {"report_version": "1.0", "tool_version": "0.1.0", "target": "x", "repo_facts": {},
                "tools": {}, "findings": [dict(f, title="t%d" % i) for i in range(n)], "not_judgeable": [],
                "summary": {"total_findings": n}}

    def test_full_when_it_fits(self):
        r = self.big_report(5, 10)
        self.assertEqual(render.fitted_body(r, render.SUMMARY_LIMIT), render.body(r))

    def test_compact_drops_detail_and_evidence(self):
        r = self.big_report(2000, 600)
        self.assertGreater(len(render.body(r).encode()), render.SUMMARY_LIMIT)
        text = render.fitted_body(r, render.SUMMARY_LIMIT)
        self.assertLessEqual(len(text.encode()), render.SUMMARY_LIMIT)
        self.assertNotIn("ddd", text)
        self.assertIn("details and evidence are omitted", text)
        self.assertIn("\n2000. **R2**", text)

    def test_lists_are_cut_when_compact_is_not_enough(self):
        r = self.big_report(40000, 10)
        text = render.fitted_body(r, render.SUMMARY_LIMIT)
        self.assertLessEqual(len(text.encode()), render.SUMMARY_LIMIT)
        self.assertIn("**Findings: 40000**", text)
        self.assertRegex(text, r"\n\d+ more finding\(s\) are not listed here\.")


class ActionYml(unittest.TestCase):
    """Static checks of action.yml (no YAML parser is bundled; the file is read as text)."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            cls.text = fh.read()

    def test_inputs(self):
        block = self.text.split("\ninputs:\n", 1)[1].split("\noutputs:\n", 1)[0]
        names = re.findall(r"^  ([a-z-]+):$", block, re.M)
        self.assertEqual(sorted(names), sorted(list(harness.INPUT_ENV) + ["licence-key"]))
        self.assertEqual(set(harness.INPUT_ENV), set(selection.INPUT_KEYS))
        for n, var in harness.INPUT_ENV.items():
            self.assertIn("%s: ${{ inputs.%s }}" % (var, n), self.text)
            self.assertEqual(var, "RG_" + n.upper().replace("-", "_"))

    def test_licence_key_value_never_reaches_a_step(self):
        # build 3 (J-43): the value reaches the licence-prep and licence steps only, as RG_LICENCE_KEY (env)
        uses = re.findall(r"^ +(\S+): \$\{\{ inputs\.licence-key \}\}$", self.text, re.M)
        self.assertEqual(uses, ["RG_LICENCE_KEY", "RG_LICENCE_KEY"])
        self.assertEqual(len(re.findall(r"inputs\.licence-key", self.text)), 2)

    def test_steps_and_tier(self):
        calls = re.findall(r"-m wrapper (\w+) --work \"\$RG_WORK\"( --tier \w+)?|-m wrapper (\w+) --work \"\$work\"",
                           self.text)
        # build 3 (J-43): the tier comes from the licence step's output through RG_TIER (J-1 resolved), and
        # setup-python / cache are pinned by SHA (J-2 resolved; the pins themselves are checked in test_build3)
        calls = re.findall(r"-m wrapper ([\w-]+) --work \"\$RG_WORK\"( --tier \S+)?|-m wrapper (\w+) --work \"\$work\"",
                           self.text)
        cmds = [(a or c, b.strip()) for a, b, c in calls]
        self.assertEqual(cmds, [("init", ""), ("licence-prep", ""), ("licence", ""),
                                ("select", '--tier "${RG_TIER:-free}"'), ("detect", ""),
                                ("render", '--tier "${RG_TIER:-free}"'), ("cleanup", "")])
        self.assertEqual(self.text.count("RG_TIER: ${{ steps.licence.outputs.tier }}"), 2)
        self.assertEqual(re.findall(r"uses: (\S+)@", self.text),
                         ["actions/setup-python", "actions/cache/restore", "actions/cache/save"])
        self.assertIn("using: 'composite'", self.text)
        self.assertNotRegex(self.text, r"run:[^\n]*\$\{\{")  # inputs reach scripts through env only


if __name__ == "__main__":
    unittest.main()
