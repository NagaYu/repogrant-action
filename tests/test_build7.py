"""Build 7 tests (BUSINESS-PHASE2-7.md): T-9, the customer-facing drafts (README.md, EULA.md, LICENSE-PAID-TERMS.md,
SURFACES.md) and DEVELOPMENT.md, checked against action.yml, the wrapper and the bundled detector (design §9 T-9; the
same idea as FlagParity's tests/test_t7.py).

Each test ties one group of statements in the documents to the constant, the function or the run that makes it true,
so that a change of behaviour without a change of the documents, or of the documents without the behaviour, fails
here. Nothing is changed in action.yml, wrapper/ or vendor/: the bundled detector is run from vendor/ with -B (no
__pycache__ is written there).

  Markers        the Polar identifiers the documents state (the pre-publication markers are gone: test_launch.py)
  Tables         the README's Inputs / Outputs / Licence states / gate / exit-code / order tables vs action.yml and
                 the wrapper (constants, selection.select, gate.*, and paid runs of the three modes)
  Numbers        every number the documents state vs the constant that makes it so
  Data           what is sent (a fake Polar on 127.0.0.1), the cache key and record, no request without a key
  Surfaces       SURFACES.md and the terms' Annex A vs what the bundled detector actually reads, the secret-name rule,
                 the not-judgeable cells of a silent repository, and the Gemini disclosure (R-14)
"""
import datetime as _dt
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
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import harness  # noqa: E402
import polar_fake as PF  # noqa: E402
import run_local  # noqa: E402
import trees  # noqa: E402
from wrapper import __main__ as entry  # noqa: E402
from wrapper import detect, diff, diff_render, gate, junit, org, org_render, render, sarif, selection  # noqa: E402
from wrapper import licence as L, licence_config, licence_state as LS, licence_verify as LV, polar  # noqa: E402

PY = shutil.which("python3.12")
VENDOR = os.path.join(ACTION, "vendor")
DOCS = ("README.md", "EULA.md", "LICENSE-PAID-TERMS.md", "SURFACES.md")
NAME = "acme/demo"
GIT = {".git/HEAD": "ref: refs/heads/main\n"}
TEMPS = []
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def tearDownModule():
    for d in TEMPS:
        shutil.rmtree(d, ignore_errors=True)


def tmp():
    d = tempfile.mkdtemp(prefix="rg-b7-")
    TEMPS.append(d)
    return d


def read(name):
    with open(os.path.join(ACTION, name), encoding="utf-8") as fh:
        return fh.read()


def flat(text):
    """Markdown with blockquote markers removed and line breaks and runs of spaces folded, for phrase checks across
    wrapped lines."""
    return re.sub(r"\s+", " ", re.sub(r"(?m)^>[ \t]?", "", text))


def section(text, heading, level=2):
    m = re.search(r"^%s %s\n(.*?)(?=^#{1,%d} |\Z)" % ("#" * level, re.escape(heading), level), text, re.S | re.M)
    if not m:
        raise AssertionError("section %r not found" % heading)
    return m.group(1)


def cells(line):
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def tables(block):
    """Every markdown table in block: [(header cells, [row cells])]."""
    out, cur = [], None
    for line in block.splitlines():
        if line.startswith("|"):
            if cur is None:
                cur = [cells(line), [], False]
            elif re.match(r"^\|(\s*-+\s*\|)+\s*$", line):
                cur[2] = True
            elif cur[2]:
                cur[1].append(cells(line))
        elif cur is not None:
            out.append((cur[0], cur[1]))
            cur = None
    if cur is not None:
        out.append((cur[0], cur[1]))
    return out


def table(block, first_header):
    for head, rows in tables(block):
        if head and head[0] == first_header:
            return head, rows
    raise AssertionError("no table whose first column is %r" % first_header)


def code(cell):
    """The single `code` value of a cell."""
    m = re.fullmatch(r"`([^`]+)`", cell)
    if not m:
        raise AssertionError("not a single code value: %r" % cell)
    return m.group(1)


def ticks(text):
    return re.findall(r"`([^`]+)`", text)


def action_meta():
    return run_local.load_action(ACTION)


def make_tree(spec, git=True):
    root = tmp()
    trees.write(root, dict(spec, **(GIT if git else {})), plant=False)
    return root


def detector(tree, name="x"):
    """The bundled detector, as the Action starts it (with -B: vendor/ stays as it is)."""
    cmd = detect.command(PY, tree, name)
    p = subprocess.run([cmd[0], "-B"] + cmd[1:], cwd=VENDOR, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=detect.child_env(os.environ))
    if p.returncode != 0:
        raise AssertionError("detector failed: %s" % p.stderr.decode("utf-8", "replace"))
    return json.loads(p.stdout.decode("utf-8"))


def inputs_dict(given):
    return {selection.INPUT_KEYS[k]: v for k, v in given.items()}


@unittest.skipIf(PY is None, "python3.12 not found")
class Markers(unittest.TestCase):
    def test_identifiers_follow_licence_config(self):
        """P-1 (T-11, 2026-11-30): the documents state the organization_id / benefit_id that licence_config sends,
        no unset-identifier marker is left, and no other identifier-shaped value appears; the product id is never
        written in the documents (the checkout link replaces the price paragraph's "Sales have not started yet"
        sentence when sales start)."""
        unset = "[" + "UNSET"
        org, ben = licence_config.ORGANIZATION_ID, licence_config.BENEFIT_ID
        self.assertTrue(isinstance(org, str) and isinstance(ben, str) and UUID.fullmatch(org) and UUID.fullmatch(ben))
        readme, terms = read("README.md"), read("LICENSE-PAID-TERMS.md")
        for doc in (readme, terms):
            self.assertIn("`%s`" % org, doc)
            self.assertIn("`%s`" % ben, doc)
            self.assertNotIn(unset, doc)
        self.assertIn("seller's organisation identifier (`%s`) and the product's benefit identifier (`%s`)"
                      % (org, ben), flat(readme))
        self.assertIn("a Polar licence key of benefit `%s`, organisation `%s`" % (ben, org), flat(terms))
        self.assertIn("Sales have not started yet; the purchase link will be given here when they start.", flat(readme))
        for name in DOCS + ("DEVELOPMENT.md",):
            self.assertLessEqual(set(UUID.findall(read(name))), {org, ben}, name)
        self.assertEqual(licence_config.provider_ref(), {"organization_id": org, "benefit_id": ben})
        for fn in os.listdir(os.path.join(ACTION, "wrapper")):   # the Action never sends a product id
            if fn.endswith(".py"):
                with open(os.path.join(ACTION, "wrapper", fn), encoding="utf-8") as fh:
                    self.assertNotIn("product_id", fh.read(), fn)
        self.assertNotIn("any non-empty key gives `PAID_UNVERIFIED`", flat(readme))
        self.assertIn("Polar identifiers in `wrapper/licence_config.py` were set on 2026-11-30, so a key Polar does not "
                      "find for RepoGrant's organisation and benefit does not open the paid features", flat(readme))

    def test_price(self):
        r, t, dev = flat(read("README.md")), flat(read("LICENSE-PAID-TERMS.md")), flat(read("DEVELOPMENT.md"))
        self.assertIn("**US$240 per GitHub account for 12 months**, a one-time purchase that does not renew "
                      "automatically", r)
        self.assertIn("\"**Term**\": 12 months from the date of purchase", t)
        self.assertIn("It does not renew automatically", t)
        self.assertIn("US$240 per GitHub account for 12 months, one-time, no automatic renewal", dev)


@unittest.skipIf(PY is None, "python3.12 not found")
class Tables(unittest.TestCase):
    readme = read("README.md")

    def ws(self):
        root = tmp()
        trees.write(root, dict(GIT), plant=False)
        for d in ("base", "head", "r1"):
            trees.write(os.path.join(root, d), dict(GIT, **{"README.md": "x\n"}), plant=False)
        return root

    def test_inputs_table_is_action_yml(self):
        _h, rows = table(section(self.readme, "Inputs"), "Input")
        names = [code(r[0]) for r in rows]
        meta = action_meta()["inputs"]
        self.assertEqual(names, list(meta))
        for n in names:
            self.assertEqual(meta[n].get("default", ""), "", n)   # "every default is empty" in action.yml
        expected = {
            "mode": "`%s`" % selection.MODES[0], "licence-key": "empty", "path": "empty (the workspace)",
            "base-path": "empty", "head-path": "empty", "repos": "empty", "repos-file": "empty",
            "max-repos": "`%d`" % org.DEFAULT_MAX_REPOS,
            "fail-on": "scan / org: `%s`; diff: `%s`" % (gate.DEFAULT_FAIL_ON, ",".join(gate.DEFAULT_DIFF_FAIL_ON)),
            "fail-on-severity": "`%s`" % gate.DEFAULT_FAIL_ON_SEVERITY,
            "fail-on-judgeability-loss": "`%s`" % str(gate.DEFAULT_JUDGEABILITY_LOSS).lower(),
            "out-dir": "`$RUNNER_TEMP/%s`" % os.path.basename(entry._out_dir("", "/ws", "/rt")),
            "keep-reports": "`false`", "on-licence-loss": "`%s`" % selection.DEFAULT_ON_LICENCE_LOSS,
            "on-error": "`%s`" % gate.DEFAULT_ON_ERROR}
        self.assertEqual({code(r[0]): r[2] for r in rows}, expected)
        self.assertIn("In `action.yml` every default is empty", flat(self.readme))

    def test_defaults_are_what_select_applies(self):
        ws = self.ws()
        s = selection.select("paid", ws, {}, NAME)
        self.assertEqual((s["mode"], s["tree"], s["on_error"], s["on_licence_loss"]),
                         ("scan", os.path.realpath(ws), "warn", "free"))
        self.assertEqual((s["gate"]["fail_on"], s["gate"]["fail_on_severity"]), ("none", "medium"))
        d = selection.select("paid", ws, inputs_dict({"mode": "diff", "base-path": "base", "head-path": "head"}),
                             NAME)
        self.assertEqual(d["input_errors"], [])
        self.assertEqual((d["gate"]["fail_on"], d["gate"]["judgeability_loss"], d["keep_reports"]),
                         (["escalation"], True, False))
        o = selection.select("paid", ws, inputs_dict({"mode": "org", "repos": "r1"}), NAME)
        self.assertEqual((o["org_input"]["max_repos"], o["gate"]["fail_on"]), (100, "none"))
        self.assertEqual(entry._out_dir("", ws, "/rt"), os.path.join("/rt", "repogrant-out"))
        self.assertEqual(entry._out_dir("o", ws, "/rt"), os.path.join(ws, "o"))   # "a relative path is under the workspace"

    def test_input_tiers_are_what_the_free_tier_ignores(self):
        given = {"mode": "scan", "path": "", "base-path": "base", "head-path": "head", "repos": "r1",
                 "repos-file": "f", "max-repos": "5", "fail-on": "any", "fail-on-severity": "high",
                 "fail-on-judgeability-loss": "true", "out-dir": "o", "keep-reports": "true",
                 "on-licence-loss": "fail", "on-error": "fail"}
        s = selection.select("free", self.ws(), inputs_dict(given), NAME)
        ignored = {m.group(1) for w in s["warnings"] for m in [re.match(r"^`([a-z-]+)` is ignored in the free tier", w)]
                   if m}
        _h, rows = table(section(self.readme, "Inputs"), "Input")
        tiers = {code(r[0]): r[1] for r in rows}
        self.assertEqual({n for n, t in tiers.items() if t == "paid"}, ignored)
        self.assertEqual({n for n, t in tiers.items() if t == "both"}, {"mode", "path", "on-licence-loss"})
        self.assertEqual(tiers["licence-key"], "—")
        self.assertEqual(s["on_licence_loss"], "fail")   # on-licence-loss is read in the free tier too
        para = re.search(r"In the free tier, the inputs that belong to the paid tier are ignored with a warning: "
                         r"(.*?)\. The summary", flat(self.readme)).group(1)
        self.assertEqual(set(ticks(para)), ignored)
        self.assertEqual(ticks(para), [n for n in action_meta()["inputs"] if n in ignored])

    def test_outputs_table_is_action_yml_and_the_runs(self):
        _h, rows = table(section(self.readme, "Outputs"), "Output")
        names = [code(r[0]) for r in rows]
        self.assertEqual(names, list(action_meta()["outputs"]))
        self.assertEqual({code(r[0]) for r in rows if r[1] == "both"}, {"licence-state"})
        self.assertTrue(all(r[1] == "paid" for r in rows if code(r[0]) != "licence-state"))
        modes = {code(r[0]): ({"scan", "diff", "org"} if r[2] == "all" else set(r[2].split(", "))) for r in rows}
        # paid runs of the three modes through the entry: which outputs carry a value
        ws = make_tree(trees.DEMO)
        for d in ("base", "head", "r1"):
            trees.write(os.path.join(ws, d), dict(trees.DEMO, **GIT), plant=False)
        runs = {"scan": {},
                "diff": {"mode": "diff", "base-path": "base", "head-path": "head", "keep-reports": "true"},
                "org": {"mode": "org", "repos": "r1\nbase"}}
        seen = {}
        for m, given in runs.items():
            res = harness.run(PY, ws, "paid", NAME, given)
            self.assertIn(res["steps"]["render"]["rc"], (0, 1), m)
            for k, v in res["outputs"].items():
                if v != "":
                    seen.setdefault(k, set()).add(m)
        expected = {k: v for k, v in modes.items() if k != "licence-state"}   # no licence step in the harness
        self.assertEqual({k: v for k, v in seen.items() if k in expected}, expected)
        free = harness.run(PY, ws, "free", NAME, {})
        self.assertEqual({k: v for k, v in free["outputs"].items() if v != "" and k in names}, {})
        # the `gate` values the table lists are the ones gate_output gives
        values = set(re.findall(r"`(pass|fail|error|off)`", dict((code(r[0]), r[3]) for r in rows)["gate"]))
        rep = {"findings": [{"check": "R1", "severity": "high"}]}
        got = {gate.gate_output(None, {"gate": {}}, 0), gate.gate_output(rep, {"gate": None}, 0),
               gate.gate_output(rep, {"gate": {}}, 1), gate.gate_output(rep, {"gate": {}}, 0)}
        self.assertEqual(values, got)

    def test_states_table_is_licence_state(self):
        _h, rows = table(section(self.readme, "Licence states"), "`licence-state`")
        states = [code(r[0]) for r in rows]
        self.assertEqual(set(states), set(LS.STATES))
        self.assertEqual(states[:3], list(LS.FREE_STATES))
        for r in rows:
            self.assertEqual(r[1], "free" if code(r[0]) in LS.FREE_STATES else "paid", r[0])
        self.assertIn("not found, revoked or disabled", dict((code(r[0]), r[2]) for r in rows)["FREE_INVALID"])
        self.assertIn("was not found, was revoked or was disabled", render.FREE_REASON["FREE_INVALID"])
        desc = action_meta()["outputs"]["licence-state"]["description"]
        self.assertEqual(set(re.findall(r"\b(?:FREE|PAID)_[A-Z_]+\b", desc)), set(LS.STATES))
        with open(os.path.join(ACTION, "wrapper", "render.py"), encoding="utf-8") as fh:
            self.assertIn('title="RepoGrant licence"', fh.read())
        self.assertIn("a `RepoGrant licence` warning annotation", self.readme)
        self.assertEqual(gate.LOST_STATES, ("FREE_INVALID", "FREE_EXPIRED"))

    def test_gate_table(self):
        _h, rows = table(section(self.readme, "Gate and exit codes"), "Mode")
        by_mode = {}
        for r in rows:
            by_mode.setdefault(r[0], []).append(r[1])
        self.assertEqual(set(by_mode), {"`scan`", "`diff`", "`org`"})
        for v in by_mode["`scan`"]:
            word = ticks(v)[0]
            self.assertIsNone(gate.parse_fail_on(word)[1], v)
            if word != "none":
                self.assertIsNotNone(gate.parse_diff_fail_on(word)[1], v)   # scan words are input errors in diff
        for v in by_mode["`diff`"]:
            word = ticks(v)[0]
            self.assertIsNone(gate.parse_diff_fail_on(word)[1], v)
            if word != "none":
                self.assertIsNotNone(gate.parse_fail_on(word)[1], v)    # diff words are input errors in scan / org
        self.assertEqual([v for v in by_mode["`scan`"] if "(default)" in v], ["`%s` (default)" % gate.DEFAULT_FAIL_ON])
        self.assertEqual([v for v in by_mode["`diff`"] if "(default)" in v],
                         ["`%s` (default)" % ",".join(gate.DEFAULT_DIFF_FAIL_ON)])
        self.assertIn("The same as `--strict`", dict(zip(by_mode["`scan`"], [r[2] for r in rows if r[0] == "`scan`"]))
                      ["`any`"])
        self.assertIn("as `--strict`", gate.describe(gate.settings("any", "")[0]))
        ws = self.ws()   # org takes the scan words and rejects the diff words
        self.assertEqual(selection.select("paid", ws, inputs_dict({"mode": "org", "repos": "r1", "fail-on": "R3"}),
                                          NAME)["input_errors"], [])
        self.assertTrue(selection.select("paid", ws, inputs_dict({"mode": "org", "repos": "r1",
                                                                  "fail-on": "escalation"}), NAME)["input_errors"])
        sev = [r for r in table(section(self.readme, "Inputs"), "Input")[1] if code(r[0]) == "fail-on-severity"][0]
        self.assertEqual(tuple(ticks(sev[3])[:3]), gate.SEVERITIES)

    def test_gate_rules(self):
        """The 'Fails (exit 1) when' column, checked on the gate functions."""
        hi, med, info = ({"check": c, "severity": s} for c, s in (("R3", "high"), ("R4", "medium"), ("R1", "info")))
        any_ = gate.settings("any", "")[0]
        self.assertTrue(all(gate.is_hit(f, any_) for f in (hi, med, info)))            # every severity
        self.assertFalse(gate.is_hit(info, gate.settings("any", "medium")[0]))          # "with fail-on-severity given"
        cls = gate.settings("R3,R4", "")[0]
        self.assertEqual([gate.is_hit(f, cls) for f in (hi, med, info)], [True, True, False])
        self.assertFalse(gate.is_hit(hi, gate.settings("none", "")[0]))
        esc = gate.diff_settings("", "", "")[0]
        doc = {"summary": {"escalation_count": 0, "judgeability_lost_count": 1, "parse_problems_added": 0},
               "findings": {"added": [med]}, "analysis_failed": {"base": False, "head": False}}
        self.assertEqual(gate.diff_hits(doc, esc)["total"], 1)                           # judgeability loss counts
        self.assertEqual(gate.diff_hits(doc, gate.diff_settings("", "", "false")[0])["total"], 0)
        self.assertEqual(gate.diff_hits(None, esc, ("base",))["analysis_failure"], 1)    # a side with no verdict
        self.assertEqual(gate.diff_hits(doc, gate.diff_settings("new-findings", "", "")[0])["new_findings"], 1)
        self.assertEqual(gate.diff_hits(doc, gate.diff_settings("new-findings", "high", "")[0])["new_findings"], 0)
        self.assertEqual(gate.diff_hits(doc, gate.diff_settings("none", "", "")[0])["total"], 0)
        repos = [{"name": "a"}, {"name": "b"}]
        self.assertEqual([h["name"] for h in gate.org_hits(repos, [{"findings": [hi]}, {"findings": []}], cls)],
                         ["a"])                                                           # one repository is enough

    def test_exit_codes(self):
        _h, rows = table(section(self.readme, "Gate and exit codes"), "Code")
        self.assertEqual([r[0] for r in rows], ["0", "1", "2"])
        X = gate.exit_code
        free, fail = {"on_licence_loss": "free"}, {"on_licence_loss": "fail"}
        self.assertEqual([X("free", free, [], 9, s) for s in LS.FREE_STATES], [0, 0, 0])
        self.assertEqual([X("free", fail, [], 0, s) for s in LS.FREE_STATES], [0, 1, 1])   # FREE_NO_KEY is not a loss
        err = [{"step": "render", "message": "x"}]
        self.assertEqual(X("paid", {"input_errors": ["e"], "on_error": "warn"}, [], 3), 2)
        self.assertEqual(X("paid", {"input_errors": [], "on_error": "fail"}, err, 3), 2)
        self.assertEqual(X("paid", {"input_errors": [], "on_error": "warn"}, err, 3), 1)
        self.assertEqual(X("paid", {"input_errors": [], "on_error": "warn"}, err, 0), 0)
        self.assertEqual(X("paid", {"input_errors": [], "on_error": "warn"}, [], 1), 1)
        self.assertEqual(X("paid", {"input_errors": [], "on_error": "warn"}, [], 0), 0)
        r = flat(self.readme)
        self.assertIn("an input error (2) wins over an internal error with `on-error: fail` (2), which wins over a "
                      "gate hit (1)", r)
        self.assertIn("`FREE_NO_KEY` is not a lost licence", r)

    def test_order_table_is_diff_order(self):
        _h, rows = table(section(self.readme, "Modes"), "Dimension")
        got = {}
        for r in rows:
            groups = [tuple(ticks(g)) for g in r[1].split(" < ")]
            got[code(r[0])] = tuple(groups)
        self.assertEqual(got, diff.ORDER)
        self.assertEqual(list(got), list(diff.DIMENSION_ORDER))
        m = re.search(r"classed as (.*?); findings are paired", flat(section(self.readme, "Modes"))).group(1)
        self.assertEqual(tuple(ticks(m)), diff.CLASSES)
        self.assertIn("a proposal of this Action, with no source", flat(self.readme))

    def test_what_it_computes(self):
        block = section(self.readme, "What it computes")
        _h, tools = table(block, "Tool (verdict key)")
        self.assertEqual(tuple(code(r[0]) for r in tools), diff.TOOL_ORDER)
        v = detector(make_tree({}))
        for r in tools:
            self.assertTrue(r[1].startswith(v["tools"][code(r[0])]["label"]), r)
        _h, dims = table(block, "Dimension")
        self.assertEqual(tuple(code(r[0]) for r in dims), diff.DIMENSION_ORDER)
        self.assertEqual(tuple(code(r[0]) for r in dims), junit.DIMENSIONS)
        self.assertEqual(tuple(c["dimension"] for c in v["tools"]["codex"]["authority"]), diff.DIMENSION_ORDER)
        _h, checks = table(block, "Check")
        self.assertEqual(tuple(code(r[0]) for r in checks), gate.CLASSES)
        self.assertEqual({code(r[0]): r[1] for r in checks}, sarif.RULE_SHORT)
        r = flat(self.readme)
        self.assertIn("a severity (`high`, `medium` or `info`)", r)
        self.assertEqual(gate.SEVERITIES, ("high", "medium", "info"))
        self.assertIn("(`tool_version` `%s`, `report_version` `%s`)" % (v["tool_version"], v["report_version"]), r)
        sources = {c["source"] for t in detector(make_tree(trees.DEMO))["tools"].values() for c in t["authority"]}
        self.assertTrue(sources <= {"config", "default", "config+default", "not-judgeable"}, sources)


@unittest.skipIf(PY is None, "python3.12 not found")
class Numbers(unittest.TestCase):
    def test_numbers(self):
        r, t = flat(read("README.md")), flat(read("LICENSE-PAID-TERMS.md"))
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            meta_text = fh.read()
        checks = [
            (r, "at most **%d** finding annotations, always `warning`", render.FREE_ANNOTATION_LIMIT, 10),
            (r, "escalations (at most %d)", diff_render.ANNOTATION_LIMIT, 50),
            (r, "the judged repositories (the first %d, then a count)", org_render.REPO_LIST_LIMIT, 50),
            (r, "At most `max-repos` repositories are judged (default %d)", org.DEFAULT_MAX_REPOS, 100),
            (r, "its %d-day grace period has ended", LS.GRACE_DAYS, 14),
            (r, "For %d days after the expiry date the paid features stay on", LS.GRACE_DAYS, 14),
            (t, "the %d-day grace period after the expiry date", LS.GRACE_DAYS, 14),
            (r, "From %d days before the expiry date", LS.NOTICE_DAYS, 30),
            (r, "less than %d hours old", int(L.FRESH.total_seconds() // 3600), 24),
            (t, "the %d-hour use of a cached verification result", int(L.FRESH.total_seconds() // 3600), 24),
            (r, "at most %d requests are made", LV.MAX_ATTEMPTS, 3),
            (r, "within %d seconds in all", int(LV.TOTAL_BUDGET_S), 30),
            (r, "kept under {:,} bytes", render.SUMMARY_LIMIT, 1_000_000),
            (r, "({:,} results, 10 MB)", sarif.MAX_RESULTS, 25000),
            (r, "uses Python %d.%d", entry.PINNED_PYTHON, (3, 12)),
            (r, "first %d hex digits of a SHA-256 hash", 8, 8),
        ]
        for doc, phrase, actual, expected in checks:
            self.assertEqual(actual, expected, phrase)
            text = phrase.format(actual) if "{" in phrase else phrase % actual
            self.assertIn(text, doc)
        self.assertEqual(sarif.MAX_BYTES, 10_000_000)
        self.assertIn("python-version: '3.12'", meta_text)
        self.assertRegex(meta_text, r"actions/setup-python@[0-9a-f]{40}  # v7\.1\.0")
        self.assertRegex(meta_text, r"actions/cache/restore@[0-9a-f]{40}  # v6\.1\.0")
        self.assertRegex(meta_text, r"actions/cache/save@[0-9a-f]{40}  # v6\.1\.0")
        self.assertIn("(`actions/setup-python` v7.1.0, `actions/cache/restore` and `actions/cache/save` v6.1.0)", r)
        lic = LS.make("PAID_VERIFIED", "2027-01-01T00:00:00Z", "0123abcd")
        self.assertEqual(LS.validate(lic)["key_hash_prefix"], "0123abcd")   # 8 hex digits, as stated
        band = render.band("free", 0, 0, True, {}, None, None, {})
        self.assertIn("at most %d annotations" % render.FREE_ANNOTATION_LIMIT, band)
        self.assertIn("A paid licence adds: %s." % "; ".join(render.PAID_FEATURES), r)

    def test_paid_files_table(self):
        _h, rows = table(section(read("README.md"), "Paid output files"), "File")
        names = set()
        for row in rows:
            names.update(ticks(row[0]))
        self.assertEqual(names, {entry.OUT_NAME, sarif.FILE_NAME, junit.FILE_NAME, diff.FILE_NAME,
                                 *entry.DIFF_REPORT_NAMES.values(), org.FILE_NAME, org.REPORTS_DIR + "/<n>.json"})
        r = flat(read("README.md"))
        for s in (diff.SCHEMA, org.SCHEMA, sarif.LOCATION_METHOD, sarif.FINGERPRINT_KEY):
            self.assertIn(s, r)
        self.assertIn("`high` → `error`, `medium` → `warning`, `info` → `note`", r)
        self.assertEqual(sarif.LEVEL, {"high": "error", "medium": "warning", "info": "note"})
        self.assertIn("(`RG-R1` … `RG-R6`)", r)
        self.assertEqual([x["id"] for x in sarif.rules()], ["RG-" + c for c in sarif.CLASSES])
        with open(os.path.join(ACTION, "wrapper", "sarif.py"), encoding="utf-8") as fh:
            src = fh.read()
        for st in ("new", "unchanged", "updated", "absent"):
            self.assertIn('"%s"' % st, src)
            self.assertIn("`%s`" % st, r)
        self.assertIn("`partialFingerprints` carries `repograntIdentity/v1`", r)


@unittest.skipIf(PY is None, "python3.12 not found")
class Data(unittest.TestCase):
    def setUp(self):
        self.fake = PF.FakePolar()

    def tearDown(self):
        self.fake.close()

    def test_what_is_sent(self):
        k = PF.key("b7")
        self.fake.behaviours[k] = ("200", PF.FAR_EXPIRY)
        res = LV.validate(LV.Request(k, {"organization_id": PF.ORG, "benefit_id": PF.BENEFIT}, 5),
                          polar.PolarAdapter(self.fake.base))
        self.assertEqual(res.outcome, LV.VALID)
        self.assertEqual(len(self.fake.requests), 1)
        rec = self.fake.requests[0]
        self.assertEqual((rec["method"], rec["path"]), ("POST", polar.PATH))
        self.assertEqual(set(json.loads(rec["body"].decode("utf-8"))), {"key", "organization_id", "benefit_id"})
        self.assertEqual(rec["headers"].get("user-agent"), "repogrant-action")
        self.assertNotIn("polar-version", rec["headers"])
        r, t = flat(read("README.md")), flat(read("LICENSE-PAID-TERMS.md"))
        self.assertIn("`POST %s%s` (Polar)" % (polar.PRODUCTION, polar.PATH), r)
        self.assertEqual(licence_config.BASE_URL, polar.PRODUCTION)
        self.assertIn("The `User-Agent` is `%s`. No `Polar-Version` header is sent." % polar.USER_AGENT, r)
        self.assertIn("with the `User-Agent` `%s`" % polar.USER_AGENT, t)
        self.assertIn("only the key's status, its benefit identifier and its expiry date are read", r)

    def test_unset_identifiers_send_nothing(self):
        """Unset identifiers (the shipped state before T-11) still stop the adapter before any request."""
        res = LV.validate(LV.Request(PF.key("b7-unset"), {"organization_id": None, "benefit_id": None}, 5),
                          polar.PolarAdapter(self.fake.base))
        self.assertEqual(res.outcome, LV.MISCONFIGURED)
        self.assertEqual(self.fake.requests, [])

    def test_no_key_no_request_no_cache(self):
        self.assertEqual(L.prepare("", "/rt", L.SystemClock(), "polar", None),
                         {"cache-key": "", "cache-restore-prefix": "", "cache-path": ""})

        class Boom(object):
            provider = "polar"

            def validate(self, req):
                raise AssertionError("a request was made without a key")
        doc, save = L.run("  \n", "", "", Boom(), {"organization_id": None, "benefit_id": None})
        self.assertEqual((doc["state"], save), ("FREE_NO_KEY", False))
        self.assertIn("Without a key, the Action's own code makes no network request and does not touch your cache",
                      flat(read("README.md")))
        self.assertIn("Without a licence key, the Action's own code makes no network request and stores nothing in "
                      "your cache", flat(read("EULA.md")))

    def test_cache_key_and_record(self):
        kh = L.key_hash("polar", "org", "k")
        primary, prefix = L.cache_keys(kh, _dt.datetime(2026, 11, 29, tzinfo=_dt.timezone.utc))
        self.assertTrue(primary.startswith(L.CACHE_PREFIX) and prefix.startswith(L.CACHE_PREFIX))
        self.assertEqual(L.CACHE_PREFIX, "repogrant-lic-v1-")
        for doc in ("README.md", "LICENSE-PAID-TERMS.md"):
            self.assertIn("`repogrant-lic-v1-`", read(doc))
        self.assertEqual(L._RECORD_FIELDS, ("schema", "key_hash", "provider", "state", "outcome", "checked_at",
                                            "last_valid_at", "expires_at"))
        self.assertEqual(kh, L.key_hash("polar", "org", "k"))
        self.assertNotEqual(kh, L.key_hash("polar", "other-org", "k"))   # the hash covers the organisation id
        self.assertIn("a SHA-256 hash of the provider, the seller's organisation identifier and the key; the provider "
                      "name; the state; the last answer (`VALID` or `INVALID`); when it was checked; when the key was "
                      "last valid; and the expiry date", flat(read("README.md")))

    def test_detector_is_offline_and_gets_two_arguments(self):
        cmd = detect.command("python", "<tree>", "<name>")
        # BR-59: -X utf8 and a one-line launcher that does what `-m repogrant` does with stdout's newline set to LF
        self.assertEqual(cmd[:6] + cmd[7:], ["python", "-E", "-s", "-X", "utf8", "-c", "check", "<tree>",
                                             "--name=<name>"])
        self.assertEqual(cmd[6], detect.LAUNCHER)
        self.assertIn("`python -E -s -X utf8 -c <launcher> check <tree> --name=<name>`", flat(read("README.md")))
        self.assertIn("the same as `python -E -s -m repogrant check <tree> --name=<name>`", flat(read("README.md")))
        self.assertEqual(detect.child_env({"RG_X": "1", "REPOGRANT_Y": "2", "PATH": "p"}), {"PATH": "p"})


def surface_rows(text, first_header):
    _h, rows = table(text, first_header)
    out = {}
    for r in rows:
        key = re.search(r"`([a-z_]+)`", r[0]).group(1)
        out[key] = [x for x in ticks(re.sub(r"\([^)]*\)", "", r[1])) if "." in x]   # notes in brackets left out
    return out


def expand(pattern):
    """A concrete file (or two) for a documented path; `**/*.x` gets one at the top and one nested."""
    if "**/" in pattern:
        d, tail = pattern.split("**/")
        name = tail.replace("*", "a")
        return [d + name, d + "nested/deeper/" + name]
    return [pattern]


@unittest.skipIf(PY is None, "python3.12 not found")
class Surfaces(unittest.TestCase):
    surfaces = read("SURFACES.md")

    def test_table_and_annex_agree(self):
        s = surface_rows(section(self.surfaces, "The table"), "Tool (verdict key)")
        a = surface_rows(section(read("LICENSE-PAID-TERMS.md"), "Annex A — Surface definitions (Action 1.x)"), "Tool")
        self.assertEqual(s, a)
        self.assertEqual(tuple(s), ("claude_code", "codex", "cursor", "copilot", "gemini_cli"))
        self.assertEqual(set(s), set(diff.TOOL_ORDER))

    def test_surfaces_are_what_the_detector_reads(self):
        """Every documented file is read for its tool, and nothing else is: the detector's `surfaces` per tool, on a
        tree holding every documented file plus files just outside each definition."""
        defs = surface_rows(section(self.surfaces, "The table"), "Tool (verdict key)")
        spec, expected = {}, {}
        for tool, pats in defs.items():
            for p in pats:
                for f in expand(p):
                    spec[f] = "{}\n" if f.endswith(".json") else ("a = 1\n" if f.endswith(".toml") else "x\n")
                    expected.setdefault(tool, set()).add(f)
        outside = [".github/copilot/settings.json", ".github/hooks/h.json", ".claude/CLAUDE.md", "REVIEW.md",
                   ".cursor/rules/notes.md", ".github/instructions/x.md", ".gemini/other.json", ".codex/other.toml",
                   ".claude/other.json", "docs/AGENTS.md"]
        for f in outside:
            spec[f] = "{}\n" if f.endswith(".json") else "x\n"
        v = detector(make_tree(spec))
        got = {t: {s["file"] for s in v["tools"][t]["surfaces"] if s["present"] and s["parsed"]} for t in v["tools"]}
        self.assertEqual(got, expected)
        # the one listed exception: a plain .md under .cursor/rules/ is named, not parsed, and changes nothing
        unparsed = {t: {s["file"] for s in v["tools"][t]["surfaces"] if s["present"] and not s["parsed"]}
                    for t in v["tools"]}
        self.assertEqual({t: f for t, f in unparsed.items() if f}, {"cursor": {".cursor/rules/notes.md"}})
        for f in outside:
            if f != ".cursor/rules/notes.md":
                self.assertFalse(any(f in g for g in list(got.values()) + list(unparsed.values())), f)
        without = dict(spec)
        del without[".cursor/rules/notes.md"]
        w = detector(make_tree(without))
        for k in ("findings", "not_judgeable", "summary"):
            self.assertEqual(v[k], w[k], k)
        self.assertEqual({t: x["authority"] for t, x in v["tools"].items()},
                         {t: x["authority"] for t, x in w["tools"].items()})
        self.assertIn("a plain `.md` file under `.cursor/rules/` is listed as a surface that is not parsed",
                      flat(self.surfaces))
        self.assertIn("it changes no cell and no finding", flat(read("LICENSE-PAID-TERMS.md")))
        self.assertIn("**instruction files only**", self.surfaces)

    def test_capture_date_and_record(self):
        with open(os.path.join(VENDOR, "MANIFEST.json"), encoding="utf-8") as fh:
            m = json.load(fh)
        commit = m["source"]["commit"]
        blob = [f for f in m["files"] if f["path"] == "SEMANTICS.md"][0]["git_blob_sha1"]
        s = flat(self.surfaces)
        self.assertIn("commit `%s`" % commit, s)
        self.assertIn("git blob `%s`" % blob, s)
        _h, rows = table(section(self.surfaces, "The table"), "Tool (verdict key)")
        self.assertTrue(all(r[2].startswith("capture date") for r in rows))
        self.assertTrue(all(r[3].startswith("2026-11-20") for r in rows))
        self.assertIn("Capture date for every tool: **2026-11-20**", flat(read("LICENSE-PAID-TERMS.md")))
        for doc in ("README.md", "LICENSE-PAID-TERMS.md", "SURFACES.md"):
            self.assertIn("2da116d", read(doc))
        self.assertTrue(commit.startswith("2da116d"))

    def test_secret_names_rule(self):
        block = flat(section(self.surfaces, "Read for every tool"))
        names = ticks(re.search(r"the names (.*?);", block).group(1))
        suffixes = ticks(re.search(r"names ending in (.*?);", block).group(1))
        nonsecret = re.search(r"except `\.envrc` and names ending in (.*?)\.", block).group(1)
        nonsecret = ticks(nonsecret)
        skipped = ticks(re.search(r"\(directories named (.*?) are skipped\)", block).group(1))
        spec, want = {}, []
        for n in names:
            spec["s/" + n] = "x\n"
            want.append("s/" + n)
        for suf in suffixes:
            spec["s/file" + suf] = "x\n"
            want.append("s/file" + suf)
        spec["s/.env.other"] = "x\n"
        want.append("s/.env.other")
        spec["s/.envrc"] = "x\n"
        for suf in nonsecret:
            spec["s/.env" + suf] = "x\n"
        for d in skipped:
            spec[d + "/.env"] = "x\n"
        spec["s/notes.txt"] = "x\n"
        v = detector(make_tree(spec))
        self.assertEqual(v["repo_facts"]["secret_paths"], sorted(want))
        self.assertTrue(v["repo_facts"]["version_controlled"])
        # a `.git` that is a file counts as not version-controlled
        root = make_tree({}, git=False)
        with open(os.path.join(root, ".git"), "w") as fh:
            fh.write("gitdir: ../x\n")
        self.assertFalse(detector(root)["repo_facts"]["version_controlled"])

    def test_not_judgeable_when_silent(self):
        v = detector(make_tree({}))
        got = {}
        for x in v["not_judgeable"]:
            if x.get("kind") == "dimension":
                got.setdefault(x["tool"], set()).add(x["dimension"])
        _h, rows = table(section(self.surfaces, "Cells that are not judged when the repository is silent"), "Tool")
        labels = {t["label"]: k for k, t in v["tools"].items()}
        doc = {labels[r[0]]: set(ticks(r[1])) for r in rows}
        self.assertEqual({k: s for k, s in doc.items() if s}, got)
        self.assertEqual(set(doc), set(v["tools"]))
        cop = {c["dimension"]: c["level"] for c in v["tools"]["copilot"]["authority"]}
        self.assertIn("(`%s`)" % cop["network_egress"], flat(self.surfaces))
        self.assertEqual(cop["auto_approval"], "none")

    def test_gemini_disclosure(self):
        with open(os.path.join(VENDOR, "SEMANTICS.md"), encoding="utf-8") as fh:
            register = flat(fh.read())
        self.assertIn("Egress is documented: `tools.sandboxNetworkAccess` defaults `false`", register)
        self.assertIn("Gemini's confinement cell is `not-judgeable`, recorded as its own row", register)
        gem = lambda v: [c for c in v["tools"]["gemini_cli"]["authority"] if c["dimension"] == "network_egress"][0]
        self.assertEqual(gem(detector(make_tree({})))["level"], "not-judgeable")
        self.assertEqual(gem(detector(make_tree({".gemini/settings.json": "{}"})))["level"], "not-judgeable")
        for val in ("false", "true"):
            c = gem(detector(make_tree({".gemini/settings.json": '{"tools": {"sandbox": %s}}' % val})))
            self.assertEqual(c["level"], "off", val)
        c = gem(detector(make_tree({".gemini/settings.json":
                                    '{"tools": {"sandbox": true, "sandboxNetworkAccess": true}}'})))
        self.assertEqual(c["level"], "on")
        dims = [c["dimension"] for c in detector(make_tree({}))["tools"]["gemini_cli"]["authority"]]
        self.assertEqual(tuple(dims), diff.DIMENSION_ORDER)   # six dimensions, no confinement dimension
        s = flat(self.surfaces)
        for phrase in ("says that Gemini CLI's **egress is documented**",
                       "**It reports Gemini CLI's `network_egress` as `not-judgeable`** when the repository does not "
                       "configure `tools.sandbox`",
                       "This includes `tools.sandbox: false`.",
                       "has six dimensions and no confinement dimension"):
            self.assertIn(phrase, s)


@unittest.skipIf(PY is None, "python3.12 not found")
class Development(unittest.TestCase):
    dev = read("DEVELOPMENT.md")

    def test_preconditions_and_conditions(self):
        _h, rows = table(section(self.dev, "Before publication (preconditions)"), "#")
        self.assertEqual([r[0] for r in rows[:4]], ["P-1", "P-2", "P-3", "P-4"])
        d = flat(self.dev)
        for c in ("**C1**", "**C5**", "T-10", "legal judgement"):
            self.assertIn(c, flat(section(self.dev, "Before sales start (conditions)")))
        self.assertNotIn("any non-empty key gives `PAID_UNVERIFIED`", d)
        self.assertIn("**set by T-11 (2026-11-30)**", d)
        self.assertIn("Before T-11 they were unset and any non-empty key gave `PAID_UNVERIFIED`", d)

    def test_maintenance_sections(self):
        for h in ("Q1. Re-check the surface documents", "Q2. When the frozen table changes (criteria)",
                  "Q3. Raising the detector version (the public repository first, design §1.5)",
                  "Q4. Following Polar's API (C6, R-12)", "Q5. Also each quarter"):
            section(self.dev, h, level=3)
        self.assertIn("the first week of January, April, July and October", flat(self.dev))
        q4 = section(self.dev, "Q4. Following Polar's API (C6, R-12)", level=3)
        self.assertEqual([r[0] for r in table(q4, "#")[1]], ["1", "2", "3", "4", "5"])
        self.assertIn("reads only `status`, `benefit_id` and `expires_at`", flat(q4))
        # the test constants Q3 names exist where it says
        with open(os.path.join(HERE, "test_build1.py"), encoding="utf-8") as fh:
            b1 = fh.read()
        for const in ("COMMIT", "TREE", "LICENSE_BLOB", "SEMANTICS_BLOB"):
            self.assertRegex(b1, r"(?m)^%s = \"[0-9a-f]{40}\"" % const)
        self.assertTrue(os.path.isfile(os.path.join(ACTION, "tools", "build_vendor.py")))
        section(self.dev, "Where records go")


if __name__ == "__main__":
    unittest.main()
