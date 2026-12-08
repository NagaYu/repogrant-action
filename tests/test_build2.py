"""Build 2 tests (BUSINESS-PHASE2-2.md): T-3 — SARIF 2.1.0, JUnit XML, the single-scan gate and the exit codes,
the paid step outputs, and I-3 for the new outputs.

  python3.12 -m unittest discover -s action/tests -v

SARIF is validated against the OASIS SARIF 2.1.0 JSON schema kept in tests/fixtures/ (its sha256 is checked first)
with tests/schema_check.py (standard library), and additionally with the `jsonschema` package when an interpreter
that has it is found (REPOGRANT_TEST_JSONSCHEMA_PYTHON, else `python3` on PATH).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from xml.etree import ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
PROJECT = os.path.dirname(ACTION)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import harness  # noqa: E402
import schema_check  # noqa: E402
import test_build1 as B1  # noqa: E402
import trees  # noqa: E402
from wrapper import gate, identity, junit, sarif  # noqa: E402

PY = B1.PY
NAME = B1.NAME
SCHEMA = os.path.join(HERE, "fixtures", "sarif-schema-2.1.0.json")
SCHEMA_SHA256 = "c3b4bb2d6093897483348925aaa73af03b3e3f4bd4ca38cef26dcb4212a2682e"   # 112,768 bytes, 2026-11-28
SCHEMA_URL = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
README_BLOB_2DA116D = "e715df76401f209295805a4edb21d2b3be91a7f4"   # README.md at main 2da116d (gh api, 2026-11-28)
OUTS = ("report-path", "sarif-path", "junit-path")
JSONSCHEMA_USED = []

PARSE_BAD = {".git/HEAD": "ref: refs/heads/main\n", ".claude/settings.json": "{ not json",
             ".mcp.json": json.dumps({"mcpServers": {"x": {"command": "npx", "args": ["-y", "x-mcp"]}}})}


def tearDownModule():
    B1.tearDownModule()


def ref_dir():
    d = B1._REF.get("dir")
    if d and not os.path.isdir(d):   # test_build1's teardown removed it
        B1._REF.clear()
    return B1.reference_cli_dir()


def read(p, mode="r"):
    with open(p, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as fh:
        return fh.read()


def paid(ws, inputs=None, **kw):
    return harness.run(PY, ws, "paid", NAME, inputs=inputs or {}, **kw)


def rcs(res):
    return {k: v["rc"] for k, v in res["steps"].items()}


def render_rc(res):
    r = rcs(res)
    others = {k: v for k, v in r.items() if k != "render"}
    return r["render"], set(others.values())


_VALIDATOR = []


def validator():
    if not _VALIDATOR:
        _VALIDATOR.append(schema_check.Validator(json.loads(read(SCHEMA))))
    return _VALIDATOR[0]


def jsonschema_python():
    cand = os.environ.get("REPOGRANT_TEST_JSONSCHEMA_PYTHON") or shutil.which("python3")
    if not cand:
        return None
    p = subprocess.run([cand, "-c", "import jsonschema"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return cand if p.returncode == 0 else None


def validate_sarif(doc):
    validator().validate(doc)
    py = jsonschema_python()
    if py:
        code = ("import json,sys,jsonschema;s=json.load(open(sys.argv[1]));d=json.load(sys.stdin);"
                "jsonschema.Draft4Validator(s).validate(d);print('ok')")
        p = subprocess.run([py, "-c", code, SCHEMA], input=json.dumps(doc).encode(), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        if p.returncode != 0:
            raise AssertionError("jsonschema: " + p.stderr.decode()[-2000:])
        JSONSCHEMA_USED.append(py)


def expected_line(text, excerpt):
    """Independent re-implementation of §3.5's excerpt text search."""
    if not excerpt:
        return None
    i = text.find(excerpt)
    return None if i < 0 else len(text[:i].split("\n"))


def synthetic(n, sev="medium", check="R2", detail_len=10, tool="claude_code"):
    f = {"check": check, "class": "preapproval-overreach", "severity": sev, "tool": tool,
         "dimension": "command_execution", "title": "t", "detail": "d" * detail_len,
         "evidence": [{"file": ".claude/settings.json", "locator": "permissions.allow[0]", "excerpt": "Bash(*)"}]}
    return {"report_version": "1.0", "tool_version": "0.1.0", "target": "x", "repo_facts": {}, "tools": {},
            "findings": [dict(f, title="t%d" % i) for i in range(n)], "not_judgeable": [],
            "summary": {"total_findings": n}}


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Sarif(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = B1.workspace(trees.DEMO)
        cls.res = paid(cls.ws, {"out-dir": "o"})
        cls.report = json.loads(read(cls.res["outputs"]["report-path"]))
        cls.doc = json.loads(read(cls.res["outputs"]["sarif-path"]))

    def test_schema_fixture_is_the_oasis_file(self):
        data = read(SCHEMA, "rb")
        self.assertEqual(len(data), 112768)
        self.assertEqual(hashlib.sha256(data).hexdigest(), SCHEMA_SHA256)
        self.assertEqual(json.loads(data)["id"], SCHEMA_URL)
        self.assertEqual(sarif.SCHEMA_URI, SCHEMA_URL)

    def test_valid_against_official_schema(self):
        self.assertEqual(self.doc["version"], "2.1.0")
        self.assertEqual(self.doc["$schema"], SCHEMA_URL)
        validate_sarif(self.doc)
        for spec in (trees.QUIET, trees.HOSTILE, PARSE_BAD):
            res = paid(B1.workspace(spec), {"fail-on": "any"})
            validate_sarif(json.loads(read(res["outputs"]["sarif-path"])))

    def test_validator_is_not_vacuous(self):
        v = validator()
        good = json.loads(json.dumps(self.doc))
        v.validate(good)
        broken = []
        b = json.loads(json.dumps(good)); b["version"] = "2.0"; broken.append(b)
        b = json.loads(json.dumps(good)); b["runs"][0]["results"][0]["level"] = "fatal"; broken.append(b)
        b = json.loads(json.dumps(good)); b["runs"][0]["results"][0]["message"] = {}; broken.append(b)
        b = json.loads(json.dumps(good)); b["runs"][0]["tool"]["driver"].pop("name"); broken.append(b)
        b = json.loads(json.dumps(good)); b["runs"][0]["results"][2]["locations"][0]["physicalLocation"][
            "region"]["startLine"] = 0; broken.append(b)
        b = json.loads(json.dumps(good)); b["runs"][0]["bogus"] = 1; broken.append(b)
        for x in broken:
            with self.assertRaises(schema_check.Invalid):
                v.validate(x)

    def test_rules_are_rg_r1_to_r6_from_the_published_readme(self):
        rules = self.doc["runs"][0]["tool"]["driver"]["rules"]
        self.assertEqual([r["id"] for r in rules], ["RG-R%d" % i for i in range(1, 7)])
        for r in rules:   # GitHub: name <= 255, descriptions <= 1024 characters
            self.assertLessEqual(len(r["name"]), 255)
            self.assertLessEqual(len(r["shortDescription"]["text"]), 1024)
            self.assertLessEqual(len(r["fullDescription"]["text"]), 1024)
        readme = os.path.join(PROJECT, "export", "README.md")
        if not os.path.isfile(readme):
            self.skipTest(B1.NEEDS_EXPORT_README)
        data = read(readme, "rb")
        self.assertEqual(B1.vendor_check.blob_sha1(data), README_BLOB_2DA116D)   # = the published main's README
        section = data.decode().split("## Checks\n", 1)[1].split("\n\nThe **semantic", 1)[0]
        items = re.findall(r"^- \*\*(R\d) — (.+?)\.\*\* (.+?)(?=\n- \*\*R|\Z)", section, re.M | re.S)
        self.assertEqual([i[0] for i in items], list(sarif.CLASSES))
        for c, short, full in items:
            self.assertEqual(sarif.RULE_SHORT[c], short)
            self.assertEqual(sarif.RULE_FULL[c], " ".join(full.replace("**", "").split()))

    def test_one_result_per_finding_in_verdict_order(self):
        res = self.doc["runs"][0]["results"]
        fs = self.report["findings"]
        self.assertEqual(len(res), len(fs))
        self.assertEqual(len(res), self.report["summary"]["total_findings"])
        want_level = {"high": "error", "medium": "warning", "info": "note"}
        for r, f in zip(res, fs):
            self.assertEqual(r["ruleId"], "RG-" + f["check"])
            self.assertEqual(r["ruleIndex"], int(f["check"][1]) - 1)
            self.assertEqual(r["level"], want_level[f["severity"]])
            self.assertTrue(r["message"]["text"].startswith(f["title"]))
            self.assertEqual(r["properties"]["evidence"], f["evidence"])

    def test_locations_by_excerpt_search(self):
        found = notfound = 0
        for r, f in zip(self.doc["runs"][0]["results"], self.report["findings"]):
            in_tree = [e for e in f["evidence"] if not e["file"].startswith("<")]
            if not in_tree:
                self.assertNotIn("locations", r)
                continue
            self.assertEqual(r["properties"]["location_method"], "excerpt-text-search")
            locs = [r["locations"][0]] + r.get("relatedLocations", [])
            self.assertEqual(len(locs), len(in_tree))
            for loc, e in zip(locs, in_tree):
                pl = loc["physicalLocation"]
                self.assertEqual(pl["artifactLocation"]["uri"], e["file"])
                want = expected_line(read(os.path.join(self.ws, e["file"])), e.get("excerpt", ""))
                self.assertEqual(pl["region"]["startLine"], want or 1)
            want0 = expected_line(read(os.path.join(self.ws, in_tree[0]["file"])), in_tree[0].get("excerpt", ""))
            self.assertEqual(r["properties"]["location_found"], want0 is not None)
            found, notfound = found + (want0 is not None), notfound + (want0 is None)
        self.assertGreater(found, 0)
        self.assertGreater(notfound, 0)   # both branches are exercised by DEMO
        self.__class__.hit_rate = (found, found + notfound)

    def test_docs_only_findings_have_no_location(self):
        n = 0
        for r, f in zip(self.doc["runs"][0]["results"], self.report["findings"]):
            docs = [e for e in f["evidence"] if e["file"].startswith("<")]
            if docs:
                self.assertEqual(r["properties"]["evidence_docs"],
                                 [{k: e[k] for k in ("excerpt", "locator", "url") if e.get(k)} for e in docs])
            if all(e["file"].startswith("<") for e in f["evidence"]):
                n += 1
                self.assertNotIn("locations", r)
                self.assertTrue(r["properties"]["evidence_docs"])
                self.assertTrue(all(d.get("url", "").startswith("https://") for d in r["properties"]["evidence_docs"]))
        self.assertEqual(n, 2)   # DEMO: the two R4 findings

    def test_partial_fingerprints_are_the_identity_key(self):
        res = self.doc["runs"][0]["results"]
        seen = {}
        fps = []
        for r, f in zip(res, self.report["findings"]):
            key = [f["check"], f["class"], f.get("tool", ""), f.get("dimension", "")]
            occ = seen.get(tuple(key), 0)
            seen[tuple(key)] = occ + 1
            want = hashlib.sha256(json.dumps(key + [occ], separators=(",", ":"), ensure_ascii=False)
                                  .encode()).hexdigest()
            self.assertEqual(r["partialFingerprints"], {"repograntIdentity/v1": want})
            self.assertEqual(r["properties"]["identity_key"], key)
            self.assertEqual(r["properties"]["identity_key_sha256"],
                             hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest())
            self.assertEqual(r["properties"]["occurrence"], occ)
            fps.append(want)
        self.assertEqual(len(set(fps)), len(fps))      # never shared inside one run
        self.assertGreater(max(seen.values()), 1)       # DEMO has duplicate keys (R6, claude_code)

    def test_fingerprint_ignores_text_and_evidence(self):
        a = synthetic(1)
        b = json.loads(json.dumps(a))
        f = b["findings"][0]
        f.update(title="other", detail="other", severity="high",
                 evidence=[{"file": "x", "locator": "y", "excerpt": "z"}])
        fa = sarif.build(a)["runs"][0]["results"][0]["partialFingerprints"]
        fb = sarif.build(b)["runs"][0]["results"][0]["partialFingerprints"]
        self.assertEqual(fa, fb)
        b["findings"][0]["dimension"] = "network_egress"
        self.assertNotEqual(fa, sarif.build(b)["runs"][0]["results"][0]["partialFingerprints"])

    def test_path_prefix_in_uri(self):
        ws = B1.tmp("rg-ws-sub2-")
        trees.write(os.path.join(ws, "pkg"), trees.DEMO)
        res = paid(ws, {"path": "pkg"})
        doc = json.loads(read(res["outputs"]["sarif-path"]))
        uris = [loc["physicalLocation"]["artifactLocation"]["uri"] for r in doc["runs"][0]["results"]
                for loc in r.get("locations", []) + r.get("relatedLocations", [])]
        self.assertTrue(uris)
        self.assertTrue(all(u.startswith("pkg/") for u in uris), uris)

    def test_no_absolute_path_no_licence_no_gate_setting(self):
        data = read(self.res["outputs"]["sarif-path"], "rb")
        self.assertNotIn(os.path.realpath(self.ws).encode(), data)
        self.assertNotIn(self.ws.encode(), data)
        self.assertNotIn(b"licen", data.lower())
        self.assertNotIn(b"fail_on", data)
        self.assertNotIn(b"fail-on", data)

    def test_reader_stays_in_the_tree(self):
        ws = B1.workspace(trees.DEMO)
        outside = B1.tmp("rg-out-")
        with open(os.path.join(outside, "secret.txt"), "w") as fh:
            fh.write("Bash(*)\n")
        os.symlink(os.path.join(outside, "secret.txt"), os.path.join(ws, "link.txt"))
        rd = sarif.tree_reader(ws)
        self.assertIsNone(rd("link.txt"))
        self.assertIsNone(rd("../" + os.path.basename(outside) + "/secret.txt"))
        self.assertIsNone(rd("<docs>"))
        self.assertIsNotNone(rd(".claude/settings.json"))


class SarifLimits(unittest.TestCase):
    def test_truncation_is_deterministic_and_keeps_the_heaviest(self):
        rep = synthetic(30, sev="medium")
        for i in (3, 7, 20):
            rep["findings"][i]["severity"] = "high"
        for i in (1, 2):
            rep["findings"][i]["severity"] = "info"
        doc = sarif.build(rep)
        full = len(doc["runs"][0]["results"])
        self.assertEqual(full, 30)
        capped = sarif.cap(doc, max_results=10)
        res = capped["runs"][0]["results"]
        self.assertEqual(len(res), 10)
        self.assertEqual([r["level"] for r in res].count("error"), 3)
        self.assertNotIn("note", [r["level"] for r in res])
        titles = [r["properties"]["title"] for r in res]
        self.assertEqual(titles, sorted(titles, key=lambda t: int(t[1:])))   # verdict order kept
        self.assertEqual(capped["runs"][0]["properties"]["truncated"]["dropped"], 20)
        self.assertEqual(sarif.dumps(capped), sarif.dumps(sarif.cap(doc, max_results=10)))
        one = len(sarif.dumps(sarif.cap(doc, max_results=1)).encode())
        by_bytes = sarif.cap(doc, max_bytes=one + 100)
        self.assertLessEqual(len(sarif.dumps(by_bytes).encode()), one + 100)
        self.assertGreaterEqual(len(by_bytes["runs"][0]["results"]), 1)

    def test_real_limits(self):
        rep = synthetic(26000, detail_len=300)
        doc = sarif.build(rep)
        data = sarif.dumps(doc).encode()
        self.assertLessEqual(len(data), sarif.MAX_BYTES)
        res = doc["runs"][0]["results"]
        self.assertLessEqual(len(res), sarif.MAX_RESULTS)
        t = doc["runs"][0]["properties"]["truncated"]
        self.assertEqual(t["dropped"], 26000 - len(res))
        self.assertLess(len(res), sarif.MAX_RESULTS)   # the byte limit, not the result limit, was the binding one
        self.__class__.measured = (len(res), len(data))


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class JUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = B1.workspace(trees.DEMO)
        cls.runs = {fo: paid(cls.ws, {"fail-on": fo}) for fo in ("", "any", "R3", "R2,R6")}
        cls.report = json.loads(read(cls.runs[""]["outputs"]["report-path"]))

    def xml(self, fo):
        return ET.fromstring(read(self.runs[fo]["outputs"]["junit-path"]))

    def test_structure(self):
        root = self.xml("")
        suites = root.findall("testsuite")
        self.assertEqual([s.get("name") for s in suites], list(self.report["tools"]) + ["cross-tool"])
        for s in suites[:-1]:
            names = [tc.get("name") for tc in s.findall("testcase")]
            dims = [c["dimension"] for c in self.report["tools"][s.get("name")]["authority"]]
            self.assertEqual(names, ["%s · %s" % (c, d) for c in ("R1", "R2", "R4", "R5") for d in dims]
                             + ["R6 · (no dimension)"])
        self.assertEqual([tc.get("name") for tc in suites[-1].findall("testcase")],
                         ["R3 · %s" % d for d in junit.DIMENSIONS])
        self.assertEqual(root.get("tests"), str(5 * 25 + 6))
        self.assertNotRegex(read(self.runs[""]["outputs"]["junit-path"]), r"timestamp|time=|hostname")

    def expected(self, fo):
        """Independent recomputation from the verdict and the gate settings."""
        s, _ = gate.settings(fo, "")
        groups = {}
        for f in self.report["findings"]:
            g = (f.get("tool") or "cross-tool", f["check"], f.get("dimension", ""))
            groups.setdefault(g, []).append(gate.is_hit(f, s))
        failures = sum(1 for v in groups.values() if any(v))
        skipped = 0
        for x in self.report["not_judgeable"]:
            if x["kind"] == "dimension":
                skipped += sum(1 for c in ("R1", "R2", "R4", "R5") if (x["tool"], c, x["dimension"]) not in groups)
            else:
                skipped += 1
        gated = sum(1 for v in groups.values() for h in v if h)
        return failures, skipped, gated

    def test_counts_match_the_verdict(self):
        for fo in self.runs:
            root = self.xml(fo)
            failures, skipped, gated = self.expected(fo)
            self.assertEqual(root.get("failures"), str(failures), fo)
            self.assertEqual(root.get("skipped"), str(skipped), fo)
            props = [{p.get("name"): p.get("value") for p in s.find("properties")} for s in root.findall("testsuite")]
            self.assertEqual(sum(int(p["findings"]) for p in props), self.report["summary"]["total_findings"])
            self.assertEqual(sum(int(p["not_judgeable"]) for p in props), self.report["summary"]["not_judgeable_count"])
            self.assertEqual(sum(int(p["gated_findings"]) for p in props), gated, fo)
            self.assertEqual(gated, len(gate.hits(self.report, gate.settings(fo, "")[0])))
            # every finding's title appears exactly once in the failure / system-out texts
            text = "".join((e.text or "") for e in root.iter() if e.tag in ("failure", "system-out"))
            for f in self.report["findings"]:
                self.assertEqual(text.count("%s (%s) %s\n" % (f["check"], f["severity"], f["title"])), 1, f["title"])

    def test_gate_decides_failure_vs_system_out(self):
        self.assertEqual(self.xml("").get("failures"), "0")
        types = {e.get("type") for e in self.xml("R3").iter("failure")}
        self.assertEqual(types, {"RG-R3"})
        types = {e.get("type") for e in self.xml("R2,R6").iter("failure")}
        self.assertEqual(types, {"RG-R2", "RG-R6"})

    def test_not_judgeable_is_skipped_with_reason(self):
        root = self.xml("any")
        reasons = {x["reason"] for x in self.report["not_judgeable"]}
        sk = list(root.iter("skipped"))
        self.assertTrue(sk)
        for e in sk:
            self.assertTrue(e.get("message").startswith("not-judgeable"))
            self.assertIn(e.get("message").split(": ", 1)[1], reasons)

    def test_parse_problem(self):
        res = paid(B1.workspace(PARSE_BAD), {"fail-on": "any"})
        rep = json.loads(read(res["outputs"]["report-path"]))
        probs = [x for x in rep["not_judgeable"] if x["kind"] == "parse-problem"]
        self.assertTrue(probs)
        root = ET.fromstring(read(res["outputs"]["junit-path"]))
        names = {tc.get("name"): tc for s in root.findall("testsuite") for tc in s.findall("testcase")}
        for p in probs:
            tc = names["parse · " + p["file"]]
            self.assertIn(p["reason"], tc.find("skipped").get("message"))

    def test_hostile_text_is_well_formed(self):
        res = paid(B1.workspace(trees.HOSTILE), {"fail-on": "any"})
        root = ET.fromstring(read(res["outputs"]["junit-path"]))
        self.assertGreater(int(root.get("failures")), 0)
        self.assertEqual(junit._x("a\x00b\x1bc"), "a�b�c")


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class GateAndExitCodes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = B1.workspace(trees.DEMO)
        cls.quiet = B1.workspace(trees.QUIET)

    def check(self, inputs, want_rc, want_gate, ws=None, n_error=None):
        res = paid(ws or self.ws, dict(inputs, **{"out-dir": "o"}))
        rc, others = render_rc(res)
        self.assertEqual((rc, others), (want_rc, {0}), inputs)
        self.assertEqual(res["outputs"]["gate"], want_gate, inputs)
        if n_error is not None:
            self.assertEqual(sum(1 for a in B1.finding_anns(res) if a["level"] == "error"), n_error, inputs)
        return res

    def test_table(self):
        self.check({}, 0, "pass", n_error=0)                                   # fail-on: none (default)
        self.check({"fail-on": "none"}, 0, "pass", n_error=0)
        self.check({"fail-on": "any"}, 1, "fail", n_error=16)
        self.check({"fail-on": "any", "fail-on-severity": "high"}, 1, "fail", n_error=11)
        self.check({"fail-on": "R3,R4,R5"}, 1, "fail", n_error=6)
        self.check({"fail-on": "r5 r1"}, 1, "fail", n_error=4)
        self.check({"fail-on": "R2", "fail-on-severity": "high"}, 1, "fail", n_error=1)
        self.check({"fail-on": "R1", "fail-on-severity": "high"}, 1, "fail", n_error=2)
        self.check({"fail-on": "any"}, 0, "pass", ws=self.quiet)               # nothing found
        res = self.check({"fail-on": "R3,R4,R5"}, 1, "fail")
        anns = B1.finding_anns(res)
        self.assertEqual({a["props"]["title"].split()[1] for a in anns if a["level"] == "error"}, {"R3", "R4", "R5"})
        self.assertIn("### Gate", res["summary"])
        self.assertIn("6 of 16 finding(s) hit the gate. Exit code 1.", res["summary"])

    def test_input_errors_exit_2(self):
        for inp in ({"fail-on": "bogus"}, {"fail-on": "any,R3"}, {"fail-on": "R7"}, {"fail-on-severity": "low"},
                    {"on-error": "maybe"}, {"mode": "everything"}, {"path": "missing"}, {"path": "../"}):
            res = self.check(inp, 2, "error", n_error=0)
            self.assertEqual(B1.finding_anns(res), [])
            self.assertEqual([res["outputs"][k] for k in OUTS], ["", "", ""])
            self.assertTrue(any(a["props"]["title"] == "RepoGrant input error" and "nothing was checked" in a["message"]
                                for a in B1.ops_anns(res)), inp)
            self.assertEqual(sorted(os.listdir(os.path.join(self.ws, "o"))), [])

    def test_no_verdict_removes_previous_outputs(self):
        ws = B1.workspace(trees.DEMO)
        good = paid(ws, {"out-dir": "o"})
        self.assertTrue(all(os.path.isfile(good["outputs"][k]) for k in OUTS))
        bad = paid(ws, {"out-dir": "o", "fail-on": "bogus"})
        self.assertEqual(os.listdir(os.path.join(ws, "o")), [])
        self.assertEqual(bad["outputs"]["gate"], "error")

    def test_free_always_exits_0_and_ignores_the_gate(self):
        for inp in ({"fail-on": "any"}, {"fail-on": "bogus", "on-error": "fail", "fail-on-severity": "x"}):
            res = harness.run(PY, self.ws, "free", NAME, inputs=inp)
            self.assertEqual(set(rcs(res).values()), {0})
            self.assertEqual(res["outputs"], {})
            self.assertEqual({a["level"] for a in res["annotations"]}, {"warning"})
            self.assertEqual(len(B1.finding_anns(res)), 10)
            msgs = [a["message"] for a in B1.ops_anns(res)]
            for n in inp:
                self.assertTrue(any(m.startswith("`%s` is ignored in the free tier" % n) for m in msgs), n)
            self.assertNotIn("### Gate", res["summary"])

    def test_internal_error_and_on_error(self):
        d = B1.tmp("rg-tamper2-")
        shutil.copytree(ACTION, os.path.join(d, "action"), ignore=shutil.ignore_patterns("__pycache__", "tests"))
        a = os.path.join(d, "action")
        with open(os.path.join(a, "vendor", "repogrant", "report.py"), "ab") as fh:
            fh.write(b"# changed\n")
        for oe, want in (("", 0), ("warn", 0), ("fail", 2)):
            res = paid(self.ws, {"on-error": oe, "fail-on": "any"}, action_dir=a)
            self.assertEqual(render_rc(res), (want, {0}), oe)
            self.assertEqual(res["outputs"]["gate"], "error")
            self.assertEqual([res["outputs"][k] for k in OUTS], ["", "", ""])
        # free: the same failure is a warning and exits 0, whatever on-error says
        res = harness.run(PY, self.ws, "free", NAME, inputs={"on-error": "fail"}, action_dir=a)
        self.assertEqual(set(rcs(res).values()), {0})

    def test_python_mismatch_is_not_an_error(self):
        py311 = shutil.which("python3.11")
        if not py311:
            self.skipTest("python3.11 not present")
        res = harness.run(py311, self.ws, "paid", NAME, inputs={"on-error": "fail"})
        self.assertTrue(any("not the pinned 3.12" in a["message"] for a in B1.ops_anns(res)))
        self.assertEqual(render_rc(res), (0, {0}))
        self.assertEqual(res["outputs"]["gate"], "pass")

    def test_mode_fallback_does_not_apply_the_gate(self):
        # build 4: paid diff is no longer a fallback (tests/test_build4.py); build 5: nor paid org (RG J-81). Build-5
        # follow-up (owner decision 2026-11-29, RG BR-35): org applies scan's gate to each judged repository
        # (tests/test_build5.py OrgGate): exit 1 here, gate `fail`, still no SARIF and no finding annotations
        res = self.check({"mode": "org", "repos": ".", "fail-on": "any"}, 1, "fail", n_error=0)
        self.assertFalse(any("has no gate" in a["message"] for a in B1.ops_anns(res)))
        self.assertEqual(res["outputs"]["sarif-path"], "")
        self.assertNotEqual(res["outputs"]["org-path"], "")

    def test_judgeability_loss_is_ignored_in_scan(self):
        res = self.check({"fail-on-judgeability-loss": "true"}, 0, "pass")
        self.assertTrue(any(a["message"].startswith("`fail-on-judgeability-loss` is ignored")
                            for a in B1.ops_anns(res)))

    def test_any_equals_strict(self):
        ref = ref_dir()
        if ref is None:
            self.skipTest(B1.NEEDS_EXPORT)
        for ws in (self.ws, self.quiet, B1.workspace(trees.HOSTILE), B1.workspace(PARSE_BAD)):
            p = subprocess.run([PY, "-m", "repogrant", "check", ws, "--name", NAME, "--strict"], cwd=ref,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            res = paid(ws, {"fail-on": "any"})
            self.assertEqual(render_rc(res)[0], p.returncode, ws)

    def test_gate_unit(self):
        self.assertEqual(gate.parse_fail_on(""), ("none", None))
        self.assertEqual(gate.parse_fail_on(" ANY "), ("any", None))
        self.assertEqual(gate.parse_fail_on("r4, R3\nR3"), (["R3", "R4"], None))
        for bad in ("any,R3", "none R1", "R0", "R7", "all", "R3;R4"):
            self.assertIsNone(gate.parse_fail_on(bad)[0], bad)
        info = {"check": "R2", "severity": "info"}
        strict, _ = gate.settings("any", "")
        self.assertTrue(gate.is_hit(info, strict))                        # any == --strict (J-24)
        self.assertFalse(gate.is_hit(info, gate.settings("any", "medium")[0]))
        self.assertTrue(gate.is_hit(info, gate.settings("any", "info")[0]))
        self.assertFalse(gate.is_hit(info, gate.settings("R2", "")[0]))   # class list: default medium
        self.assertTrue(gate.is_hit(info, gate.settings("R2", "info")[0]))
        self.assertFalse(gate.is_hit({"check": "R2", "severity": "not-judgeable"}, gate.settings("R2", "info")[0]))
        self.assertFalse(gate.is_hit(info, None))
        self.assertEqual(gate.exit_code("free", {"input_errors": ["x"]}, [{"step": "detect"}], 5), 0)
        self.assertEqual(gate.exit_code("paid", {"input_errors": ["x"]}, [], 5), 2)
        self.assertEqual(gate.exit_code("paid", {"on_error": "fail"}, [{"step": "detect"}], 5), 2)
        self.assertEqual(gate.exit_code("paid", {"on_error": "warn"}, [{"step": "detect"}], 5), 1)
        self.assertEqual(gate.exit_code("paid", {"on_error": "fail"}, [{"step": "python"}], 0), 0)


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class Invariants2(unittest.TestCase):
    def test_i3_sarif_and_junit_bytes(self):
        """Same verdict -> same SARIF bytes whatever the gate settings, key, time zone, locale; same JUnit bytes for
        the same gate settings. The verdict stays byte-identical to the CLI (I-1)."""
        ws = B1.workspace(trees.DEMO)
        variants = [({}, False, {}), ({"fail-on": "any"}, True, {}), ({"fail-on": "R3", "fail-on-severity": "high"},
                    False, {"TZ": "Pacific/Kiritimati", "LANG": "C", "LC_ALL": "C"}),
                    ({"mode": "scan", "on-error": "fail"}, True, {"TZ": "America/Adak"})]
        # build 4: the diff variant became org; build 5: org is implemented too (no SARIF / JUnit), so the "gate not
        # applied" JUnit is checked on the function below (RG J-81)
        sarifs, reports, junits = set(), set(), {}
        for inp, key, env in variants:
            res = harness.run(PY, ws, "paid", NAME, inputs=inp, licence_key_given=key, extra_env=env)
            sarifs.add(read(res["outputs"]["sarif-path"], "rb"))
            reports.add(read(res["outputs"]["report-path"], "rb"))
            applied = gate.settings(inp.get("fail-on"), inp.get("fail-on-severity"))[0]
            junits.setdefault(json.dumps(applied, sort_keys=True), set()).add(read(res["outputs"]["junit-path"], "rb"))
        self.assertEqual(len(sarifs), 1)
        self.assertEqual(len(reports), 1)
        for k, v in junits.items():
            self.assertEqual(len(v), 1, k)
        # the none-gate JUnit equals the gate-not-applied JUnit
        none_junit = junits[json.dumps(gate.settings("", "")[0], sort_keys=True)]
        self.assertEqual(none_junit, {junit.build(json.loads(next(iter(reports))), None).encode("utf-8")})
        ref = ref_dir()
        if ref:
            self.assertEqual(reports.pop(), harness.cli(PY, ref, ws, NAME)[1])

    def test_i3_functions_of_the_verdict(self):
        ws = B1.workspace(trees.DEMO)
        res = paid(ws)
        data = read(res["outputs"]["report-path"])
        rd = sarif.tree_reader(ws)
        a = sarif.dumps(sarif.build(json.loads(data), "", rd))
        self.assertEqual(a, read(res["outputs"]["sarif-path"]))
        self.assertEqual(a, sarif.dumps(sarif.build(json.loads(data), "", sarif.tree_reader(ws))))
        s = gate.settings("any", "")[0]
        self.assertEqual(junit.build(json.loads(data), s), junit.build(json.loads(data), s))

    def test_new_modules_use_no_clock_network_or_randomness(self):
        bad = re.compile(r"^\s*(import|from)\s+(time|datetime|random|socket|urllib\.request|http|ssl|secrets|uuid)\b",
                         re.M)
        for m in ("sarif", "junit", "gate", "identity"):
            src = read(os.path.join(ACTION, "wrapper", m + ".py"))
            self.assertIsNone(bad.search(src), m)
            self.assertNotRegex(src, r"environ|getenv", m)

    def test_paid_outputs_and_files(self):
        ws = B1.workspace(trees.DEMO)
        res = paid(ws, {"out-dir": "o"})
        o = res["outputs"]
        self.assertEqual(sorted(o), sorted(OUTS + ("finding-count", "gate")))
        self.assertEqual(sorted(os.listdir(os.path.join(ws, "o"))), ["junit.xml", "repogrant.sarif", "report.json"])
        self.assertEqual(o["sarif-path"], os.path.join(ws, "o", "repogrant.sarif"))
        self.assertEqual(o["junit-path"], os.path.join(ws, "o", "junit.xml"))
        self.assertIn("SARIF 2.1.0: `%s`" % o["sarif-path"], res["summary"])


class ActionYml2(unittest.TestCase):
    def test_outputs(self):
        text = read(os.path.join(ACTION, "action.yml"))
        block = text.split("\noutputs:\n", 1)[1].split("\nruns:\n", 1)[0]
        names = re.findall(r"^  ([a-z-]+):$", block, re.M)
        # build 3 (J-43): `licence-state` added first (the only output in the free tier)
        # build 4: `diff-path` and `escalation-count` appended (mode diff); build 5: `org-path`, `repo-count` (mode org)
        self.assertEqual(names, ["licence-state", "report-path", "finding-count", "sarif-path", "junit-path", "gate",
                                 "diff-path", "escalation-count", "org-path", "repo-count"])
        for n in names:
            self.assertIn("value: ${{ steps.render.outputs.%s }}" % n, block)


if __name__ == "__main__":
    unittest.main()
