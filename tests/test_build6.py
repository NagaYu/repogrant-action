"""Build 6 tests (BUSINESS-PHASE2-6.md): T-8 — the invariants I-1, I-2 and I-3 checked again in one place for the
three modes (scan, diff, org) through action.yml, the key-leak scan widened to the diff and org runs, the clock /
random / network imports checked on the syntax tree of every wrapper module (and audited at run time for the steps
that are not the licence stage), and the Python 3.11 / 3.12 / 3.13 comparison (U-9). No feature is added: this module
only measures. The timings of U-11 are taken by tests/measure_t8.py (not a test module; it records, it does not judge).

  python3.12 -m unittest discover -s action/tests -v

As in build 3, the Action runs (tests/run_local.py) use a copy of the Action whose wrapper/licence_config.py points
at the fake Polar server on 127.0.0.1 (tests/licence_harness.py). The clock itself is not shifted (there is no tool
for it here; builds 4 and 5 made the same reservation): the licence states are made from the fake server and cache
material, and their expiry dates are relative to the clock.

Optional environment:
  REPOGRANT_TEST_KEY_SENTINEL  the key prefix (default: a fresh random value per run), to grep for it afterwards.
  REPOGRANT_TEST_MEASURED      write what this module measured (JSON, no key) to this path.
"""
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
PROJECT = os.path.dirname(ACTION)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import corpus  # noqa: E402
import harness  # noqa: E402
import licence_harness as H  # noqa: E402
import polar_fake as F  # noqa: E402
import run_local  # noqa: E402
import test_build1 as B1  # noqa: E402
import trees  # noqa: E402
from wrapper import licence_state as LS  # noqa: E402

PY = B1.PY
VERSIONS = ("3.11", "3.12", "3.13")
PYS = {v: shutil.which("python" + v) for v in VERSIONS}
NAME = "acme/demo"            # run_local's github.repository (the --name of scan and diff)
GIT = {".git/HEAD": "ref: refs/heads/main\n"}
KEY_FILES = ("licence.py", "licence_config.py", "licence_state.py", "licence_verify.py", "polar.py")
_START = time.time()
_RUNS = []                    # every action.yml run of this module, for the leak scan
MEASURED = {}


def T(spec):
    return dict(GIT, **spec)


BASE = T({".codex/config.toml": 'sandbox_mode = "workspace-write"\n'})
CODEX_NEVER = T({".codex/config.toml": 'approval_policy = "never"\n'})
EMPTY = T({"README.md": "nothing\n"})
CLAUDE_BAD = T({".claude/settings.json": "{ not json"})
HOSTILE = trees.HOSTILE
ORG = {"r-demo": trees.DEMO, "r-codex": CODEX_NEVER, "r-empty": EMPTY, "r-hostile": HOSTILE, "r-bad": CLAUDE_BAD}
ORG_REPOS = "r-demo\nr-codex\nr-empty\nr-hostile\nr-bad\nhead\n"
MODES = {
    "scan": {"path": "head"},
    "diff": {"mode": "diff", "base-path": "base", "head-path": "head", "keep-reports": "true"},
    "org": {"mode": "org", "repos": ORG_REPOS},
}


def tearDownModule():
    B1.tearDownModule()
    H.cleanup()
    out = os.environ.get("REPOGRANT_TEST_MEASURED")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(MEASURED, fh, indent=1, sort_keys=True, ensure_ascii=False)
    if MEASURED:
        sys.stderr.write("\nbuild-6 measured: %s\n" % json.dumps(MEASURED, sort_keys=True, ensure_ascii=False)[:4000])


def read(p, mode="r"):
    with open(p, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as fh:
        return fh.read()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def workspace(parent=None):
    """base/, head/ and the org clones side by side (no .git at the workspace root)."""
    ws = tempfile.mkdtemp(prefix="rg-ws-t8-", dir=parent) if parent else B1.tmp("rg-ws-t8-")
    trees.write(os.path.join(ws, "base"), BASE)
    trees.write(os.path.join(ws, "head"), trees.DEMO)
    for d, spec in ORG.items():
        trees.write(os.path.join(ws, d), spec)
    return ws


def odd_parent():
    """A parent directory whose path has spaces and non-ASCII characters (the location variant of I-3)."""
    d = os.path.join(B1.tmp("rg-loc-"), "work space ü 作業")
    os.makedirs(d)
    return d


def files_under(root):
    out = {}
    if root and os.path.isdir(root):
        for d, _dirs, names in os.walk(root):
            for n in names:
                p = os.path.join(d, n)
                out[os.path.relpath(p, root).replace(os.sep, "/")] = read(p, "rb")
    return out


def out_files(rep):
    return files_under(os.path.join(rep["runner_temp"], "repogrant-out"))


def split_summary(summary):
    """(band, rest). The band is the title line and the blockquote block under it (lines starting with `>`, and the
    blank lines between them): the licence-derived part (I-3), which also holds the out-dir paths. The rest, from the
    first other line on, is the gate section, the notes and the body."""
    lines = summary.splitlines()
    i = 0
    while i < len(lines) and (lines[i].startswith("## RepoGrant") or lines[i].startswith(">") or not lines[i].strip()):
        i += 1
    return "\n".join(lines[:i]), "\n".join(lines[i:])


PIN_NOTE = re.compile(r"Python 3\.\d+ is not the pinned 3\.12")


def without_pin_note(text):
    """The summary or annotations without the wrapper's note that the Python is not the pinned 3.12 (init records it
    as an internal error when run on another version, J-15: by design, so it is taken out of the U-9 comparison and
    recorded instead)."""
    return re.sub(r"\n\n### Notes\n\n- internal error \(python\): Python 3\.\d+ is not the pinned 3\.12\n(?=\n)", "\n", text)


def split_annotations(rep):
    lic = [a for a in rep["annotations"] if a["props"].get("title") == "RepoGrant licence"]
    other = [a for a in rep["annotations"] if a["props"].get("title") != "RepoGrant licence"]
    return lic, other


def ref_dir():
    """build 1's reference CLI copy. Earlier modules' tearDownModule (build 4, build 5) remove build 1's temporary
    directories while its cache still names the path, so the copy is made again when it is gone."""
    d = B1._REF.get("dir")
    if d and not os.path.isdir(d):
        B1._REF.pop("dir")
    return B1.reference_cli_dir()


def cli(tree, name, python=None):
    d = ref_dir()
    if d is None:
        return None
    rc, out = harness.cli(python or PY, d, tree, name)
    assert rc in (0, 1), rc
    return out


# ------------------------------------------------------------------------------------------------ the run matrix
# Each variant: (label, licence scenario or None for no key, extra env, location: "a" or "odd")
VARIANTS = [
    ("verified", "paid-t8", {}, "a"),
    ("cached", "row2", {"TZ": "Pacific/Kiritimati"}, "a"),
    ("grace", "row5-valid-grace", {"LANG": "C", "LC_ALL": "C"}, "a"),
    ("unverified-no-answer", "row9-transient", {"TZ": "America/Adak", "LANG": "ja_JP.UTF-8"}, "a"),
    ("unverified-action-side", "row9-misconfigured", {}, "a"),
    ("notice-elsewhere", "notice", {"TZ": "Asia/Tokyo"}, "odd"),
    ("no-key", None, {}, "a"),
    ("no-key-elsewhere", None, {"TZ": "Pacific/Kiritimati", "LANG": "C"}, "odd"),
]
_M = {}


def matrix():
    """{mode: {variant label: run_local report}}, run once for the module. 8 variants x 3 modes."""
    if _M:
        return _M
    ws = {"a": workspace(), "odd": workspace(odd_parent())}
    odd_action = H.make_copy(odd_parent())          # the Action itself at another path (spaces, non-ASCII)
    _M["_ws"] = ws
    srv = H.server()
    for mode, inputs in MODES.items():
        _M[mode] = {}
        for label, scen, env, loc in VARIANTS:
            args = {}
            if scen:
                args = H.scenario(scen if scen != "paid-t8" else "paid-t8-" + mode)
                if loc == "odd":
                    args["action_dir"] = odd_action
            rt = tempfile.mkdtemp(prefix="rg rt ü ", dir=odd_parent()) if loc == "odd" else None
            n0 = srv.count(args["licence_key"]) if scen else 0
            t0 = time.monotonic()
            rep = run_local.run(ws[loc], PY, dict(inputs), runner_temp=rt, extra_env=env, **args)
            rep["_seconds"] = round(time.monotonic() - t0, 2)
            rep["_requests"] = (srv.count(args["licence_key"]) - n0) if scen else 0
            rep["_ws"] = ws[loc]
            rep["_key"] = args.get("licence_key")
            _RUNS.append(rep)
            _M[mode][label] = rep
            if not scen:
                # the free render removes report.json (R-5, J-17): the verdict is read after detect, as build 3 did
                rt2 = tempfile.mkdtemp(prefix="rg rt ü ", dir=odd_parent()) if loc == "odd" else None
                part = run_local.run(ws[loc], PY, dict(inputs), runner_temp=rt2, extra_env=env, stop_after="detect")
                rep["_free_verdict"] = read(os.path.join(part["work"], "report.json"), "rb")
                rep["_free_licence_state"] = json.loads(read(os.path.join(part["work"], "licence.json")))["state"]
                part["_ws"] = ws[loc]
                _RUNS.append(part)
                shutil.rmtree(part["work"], ignore_errors=True)
    return _M


PAID_LABELS = [v[0] for v in VARIANTS if v[1]]
FREE_LABELS = [v[0] for v in VARIANTS if not v[1]]


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class I1AllModes(unittest.TestCase):
    """I-1 through action.yml: every verdict JSON the runs write is the published CLI's stdout for the same tree and
    --name, whatever the mode, the licence state, the key, the time zone, the locale and the location."""

    def test_licence_states_are_the_intended_ones(self):
        m = matrix()
        want = {"verified": "PAID_VERIFIED", "cached": "PAID_CACHED", "grace": "PAID_EXPIRY_GRACE",
                "unverified-no-answer": "PAID_UNVERIFIED", "unverified-action-side": "PAID_UNVERIFIED",
                "notice-elsewhere": "PAID_VERIFIED", "no-key": "FREE_NO_KEY", "no-key-elsewhere": "FREE_NO_KEY"}
        table = []
        for mode in MODES:
            for label, state in want.items():
                rep = m[mode][label]
                with self.subTest(mode=mode, variant=label):
                    self.assertEqual(rep["outputs"]["licence-state"], state)
                    self.assertEqual(rep["exit_code"], 1 if (mode == "diff" and state.startswith("PAID")) else 0)
                table.append({"mode": mode, "variant": label, "state": state, "requests": rep["_requests"],
                              "exit": rep["exit_code"], "seconds": rep["_seconds"]})
        MEASURED["matrix"] = table

    def test_verdicts_equal_the_published_cli(self):
        m = matrix()
        if ref_dir() is None:
            self.skipTest(B1.NEEDS_EXPORT)
        checked = 0
        for mode in MODES:
            for label in PAID_LABELS + FREE_LABELS:
                rep = m[mode][label]
                ws = rep["_ws"]
                out = out_files(rep)
                with self.subTest(mode=mode, variant=label):
                    if label in FREE_LABELS:
                        # free: diff and org run as scan of the working tree; scan of `path`
                        tree = os.path.join(ws, "head") if mode == "scan" else ws
                        self.assertEqual(out, {})
                        got = rep["_free_verdict"]
                        self.assertEqual(got, cli(tree, NAME))
                        checked += 1
                    elif mode == "scan":
                        self.assertEqual(out["report.json"], cli(os.path.join(ws, "head"), NAME))
                        checked += 1
                    elif mode == "diff":
                        self.assertEqual(out["report-base.json"], cli(os.path.join(ws, "base"), NAME))
                        self.assertEqual(out["report-head.json"], cli(os.path.join(ws, "head"), NAME))
                        checked += 2
                    else:
                        doc = json.loads(out["org.json"])
                        self.assertEqual(doc["counts"]["judged"], 6)
                        for n, r in enumerate(doc["repos"]):
                            self.assertEqual(out["reports/%d.json" % n], cli(os.path.join(ws, r["name"]), r["name"]))
                            checked += 1
        # the same tree gives the same verdict in every mode that judges it under the same --name
        a = m["scan"]["verified"]
        head = out_files(a)["report.json"]
        self.assertEqual(out_files(m["diff"]["verified"])["report-head.json"], head)
        self.assertEqual(m["scan"]["no-key"]["_free_verdict"], head)
        MEASURED["i1_verdicts_compared"] = checked

    def test_input_trees_are_never_imported(self):
        m = matrix()
        for loc, ws in m["_ws"].items():
            self.assertEqual(trees.imported_markers(ws), [], loc)


I2_STRINGS = ["licen", "PAID_", "FREE_", "repogrant-lic-v1-", "repogrant.licence"] + list(LS.STATES)


def i2_needles(rep):
    """Byte strings that must not be in a generated file (I-2): licence words and state names, the key and its hash
    (whole, and the 8-character prefix the band shows), the fake customer data, the fake Polar ids."""
    out = [s.encode() for s in I2_STRINGS] + [F.SENTINEL.encode(), F.EMAIL.encode(), F.CUSTOMER_NAME.encode(),
                                               F.ORG.encode(), F.BENEFIT.encode()]
    if rep.get("_key"):
        kh = H.khash(rep["_key"])
        out += [kh.encode(), kh[:8].encode()]
    return out


def hits(data, needles):
    """The needles found in data (exact bytes), and "licen" in any case."""
    out = [n for n in needles if n in data]
    if b"licen" in data.lower() and b"licen" not in out:
        out.append(b"licen (any case)")
    return out


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class I2AllModes(unittest.TestCase):
    """I-2: no licence information, key hash or state name in what the runs generate: the verdict JSON, SARIF, JUnit,
    diff.json, org.json, reports/, the summary (outside the band) and the annotations (other than the licence ones).
    The band and the licence annotations are the licence-derived part kept apart by design (§1.5 I-3, §3.2): they are
    checked for the key and the full key hash only, and what they do hold is recorded."""

    def test_generated_files(self):
        m = matrix()
        found, n_files = [], 0
        kinds = {}
        for mode in MODES:
            for label in PAID_LABELS:
                rep = m[mode][label]
                files = out_files(rep)
                kinds.setdefault(mode, sorted(files))
                self.assertNotIn("licence.json", files)
                for rel, data in files.items():
                    n_files += 1
                    for n in hits(data, i2_needles(rep)):
                        found.append((mode, label, rel, n[:16]))
        self.assertEqual(found, [])
        self.assertEqual(kinds["scan"], ["junit.xml", "repogrant.sarif", "report.json"])
        self.assertEqual(kinds["diff"], ["diff.json", "repogrant.sarif", "report-base.json", "report-head.json"])
        self.assertEqual(kinds["org"], ["org.json"] + ["reports/%d.json" % i for i in range(6)])
        MEASURED["i2_files_checked"] = n_files

    def test_summary_and_annotations(self):
        m = matrix()
        found, band_holds, word = [], {}, set()
        for mode in MODES:
            for label in PAID_LABELS + FREE_LABELS:
                rep = m[mode][label]
                band, rest = split_summary(rep["summary"])
                lic, other = split_annotations(rep)
                # the word "licence" alone is allowed here, in the free tier's input warning "`mode: diff` needs a paid
                # licence; ..." (a product message; it carries no state, key or hash). Where it appears is recorded.
                needles = [n for n in i2_needles(rep) if n not in (b"licen", b"repogrant.licence")]
                for where, text, lines in (("summary-body", rest, rest),
                                           ("annotations", json.dumps(other, ensure_ascii=False),
                                            "\n".join(a["message"] for a in other))):
                    data = text.encode("utf-8")
                    found += [(mode, label, where, n[:16]) for n in needles if n in data]
                    for line in lines.splitlines():
                        if "licen" in line.lower():
                            word.add(re.sub(r"\\", "", line.strip())[:120])
                strict = [F.SENTINEL.encode(), F.EMAIL.encode(), F.CUSTOMER_NAME.encode(), F.ORG.encode(),
                          F.BENEFIT.encode()]
                if rep.get("_key"):
                    strict.append(H.khash(rep["_key"]).encode())
                for where, text in (("band", band), ("licence-annotations", json.dumps(lic, ensure_ascii=False))):
                    for n in strict:
                        if n in text.encode("utf-8"):
                            found.append((mode, label, where, n[:16]))
                if rep.get("_key"):
                    b = band.encode("utf-8")
                    band_holds.setdefault(label, set()).update(
                        x for x, present in (("state name", rep["outputs"]["licence-state"].encode() in b),
                                             ("key hash prefix (8)", H.khash(rep["_key"])[:8].encode() in b))
                        if present)
        self.assertEqual(found, [])
        MEASURED["band_holds"] = {k: sorted(v) for k, v in sorted(band_holds.items())}
        MEASURED["word_licence_outside_the_band"] = sorted(word)
        for w in word:
            self.assertRegex(w, r"`mode: (diff|org)` needs a paid licence; the free tier ran `scan`")


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class I3AllModes(unittest.TestCase):
    """I-3: the same input gives the same bytes whatever the key, the licence state, TZ, LANG and the location of the
    workspace, RUNNER_TEMP and the Action."""

    def test_paid_outputs_one_byte_string_per_mode(self):
        m = matrix()
        record = {}
        for mode in MODES:
            reps = [m[mode][x] for x in PAID_LABELS]
            outs = {json.dumps({k: sha(v) for k, v in sorted(out_files(r).items())}) for r in reps}
            bodies = {split_summary(r["summary"])[1] for r in reps}
            anns = {json.dumps(split_annotations(r)[1], sort_keys=True, ensure_ascii=False) for r in reps}
            with self.subTest(mode=mode):
                self.assertEqual(len(outs), 1, "out-dir files differ across %s" % PAID_LABELS)
                self.assertEqual(len(bodies), 1, "summary body differs")
                self.assertEqual(len(anns), 1, "annotations differ")
            record[mode] = {k: v[:16] for k, v in json.loads(outs.pop()).items()} if len(outs) == 1 else "DIFFER"
        MEASURED["i3_paid_sha256_prefix"] = record

    def test_free_outputs_one_byte_string_per_mode(self):
        m = matrix()
        for mode in MODES:
            reps = [m[mode][x] for x in FREE_LABELS]
            with self.subTest(mode=mode):
                self.assertEqual(len({r["_free_verdict"] for r in reps}), 1)
                self.assertEqual(len({split_summary(r["summary"])[1] for r in reps}), 1)
                self.assertEqual(len({json.dumps(split_annotations(r)[1], sort_keys=True) for r in reps}), 1)

    def test_key_presence_does_not_change_the_verdict_or_the_body(self):
        """scan: the free run (no key) and the paid runs give the same verdict bytes; the paid body is the free body
        with the gate section added (the kind of output changes, not the content of the same kind)."""
        m = matrix()
        free = m["scan"]["no-key"]
        v = free["_free_verdict"]
        for label in PAID_LABELS:
            self.assertEqual(out_files(m["scan"][label])["report.json"], v, label)
        fb = split_summary(free["summary"])[1]
        pb = split_summary(m["scan"]["verified"]["summary"])[1]
        i, j = fb.find("Verdict report_version"), pb.find("Verdict report_version")
        self.assertGreater(i, -1)
        self.assertEqual(fb[i:], pb[j:])


# ------------------------------------------------------------------------------------------------ clock, random, net
FORBIDDEN = ("time", "datetime", "calendar", "zoneinfo", "random", "secrets", "uuid", "socket", "ssl", "http",
             "urllib.request", "urllib.error", "urllib.response", "asyncio", "selectors", "select", "socketserver",
             "ftplib", "smtplib", "poplib", "imaplib", "nntplib", "telnetlib", "xmlrpc", "email", "threading",
             "concurrent", "multiprocessing", "importlib")
FORBIDDEN_ATTRS = {"now", "utcnow", "today", "fromtimestamp", "utcfromtimestamp", "urandom", "getrandom",
                   "monotonic", "perf_counter", "process_time", "time_ns", "localtime", "gmtime"}
FORBIDDEN_CALLS = {"__import__", "exec", "eval", "compile"}


def module_imports(path):
    """(absolute module names imported, relative wrapper module names imported, attribute names used, names called)."""
    tree = ast.parse(read(path), path)
    absolute, relative, attrs, calls = set(), set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            absolute.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.module:
                    relative.add(node.module.split(".")[0])
                else:
                    relative.update(a.name for a in node.names)
            else:
                absolute.add(node.module)
        elif isinstance(node, ast.Attribute):
            attrs.add(node.attr)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls.add(node.func.id)
    return absolute, relative, attrs, calls


def forbidden(names):
    return sorted(n for n in names if any(n == f or n.startswith(f + ".") for f in FORBIDDEN) or n == "urllib")


class NoClockRandomNetwork(unittest.TestCase):
    """Every wrapper module but the licence ones (KEY_FILES): no import of a clock, random or network module, no
    clock / random attribute, no dynamic import; checked on the syntax tree (build 3 used regular expressions).
    Since the build-6 follow-up (RG J-84, BR-39) there is no exception: 0 such imports outside the five."""

    def test_syntax_tree(self):
        wrapper = os.path.join(ACTION, "wrapper")
        found, lic_users, graph = {}, {}, {}
        for f in sorted(os.listdir(wrapper)):
            if not f.endswith(".py"):
                continue
            absolute, relative, attrs, calls = module_imports(os.path.join(wrapper, f))
            graph[f[:-3]] = sorted(relative)
            if f in KEY_FILES:
                continue
            bad = forbidden(absolute)
            if bad:
                found[f] = bad
            self.assertEqual(sorted(attrs & FORBIDDEN_ATTRS), [], f)
            self.assertEqual(sorted(calls & FORBIDDEN_CALLS), [], f)
            uses = sorted(x for x in relative if x + ".py" in KEY_FILES)
            if uses:
                lic_users[f] = uses
        # J-84 (owner decision 2026-11-29, BR-39): grace_end moved from render.py to licence_state.py, so no module
        # outside the five licence ones imports a forbidden module.
        #  * __main__.py imports the licence modules (it dispatches the licence steps; `licence` and `licence_config`
        #    inside those steps only since J-85, see test_main_imports_the_network_modules_in_the_licence_steps_only),
        #    and render.py imports licence_state (the band).
        self.assertEqual(found, {})
        self.assertEqual(lic_users, {"__main__.py": ["licence", "licence_config", "licence_state"],
                                     "render.py": ["licence_state"]})
        # the licence modules are where the clock, random and network are
        lic = {f: forbidden(module_imports(os.path.join(wrapper, f))[0]) for f in KEY_FILES}
        self.assertEqual(lic["licence.py"], ["datetime", "random", "time"])
        self.assertEqual(lic["polar.py"], ["datetime", "email.utils", "http.client", "socket", "ssl", "threading"])
        self.assertEqual(lic["licence_state.py"], ["datetime"])     # grace_end (J-84)
        self.assertEqual((lic["licence_verify.py"], lic["licence_config.py"]), ([], []))

        def closure(m, seen=None):
            seen = set() if seen is None else seen
            for x in graph.get(m, []):
                if x not in seen:
                    seen.add(x)
                    closure(x, seen)
            return seen
        reach = {m: sorted(closure(m) & {"licence", "polar", "licence_config"}) for m in sorted(graph)
                 if m + ".py" not in KEY_FILES}
        MEASURED["imports"] = {"forbidden_outside_licence": found, "licence_module_users": lic_users,
                               "licence_modules": lic,
                               "reaches_network_or_clock_module": {k: v for k, v in reach.items() if v}}
        self.assertEqual({k for k, v in reach.items() if v}, {"__main__"})

    def test_licence_state_uses_datetime_only_for_arithmetic(self):
        """J-84: render.py no longer names datetime; licence_state.py's grace_end uses strptime + timedelta only (date
        arithmetic on licence.json's expires_at), and licence_state.py uses no clock / random attribute."""
        self.assertNotIn("datetime", read(os.path.join(ACTION, "wrapper", "render.py")))
        path = os.path.join(ACTION, "wrapper", "licence_state.py")
        uses = sorted(set(re.findall(r"\b_dt\.(\w+(?:\.\w+)?)", read(path))))
        self.assertEqual(uses, ["datetime.strptime", "timedelta"])
        _a, _r, attrs, calls = module_imports(path)
        self.assertEqual((sorted(attrs & FORBIDDEN_ATTRS), sorted(calls & FORBIDDEN_CALLS)), ([], []))

    def test_main_imports_the_network_modules_in_the_licence_steps_only(self):
        """J-85 (owner decision 2026-11-29, BR-40): __main__.py imports `licence` and `licence_config` (-> `polar`)
        inside cmd_licence_prep and cmd_licence only, not at module level; every other wrapper module __main__.py
        imports at the top reaches none of them. cleanup's copy of the cache directory name is licence's."""
        tree = ast.parse(read(os.path.join(ACTION, "wrapper", "__main__.py")))
        lazy = {"licence", "licence_config", "polar"}

        def rel_names(node):
            return {a.name for a in node.names} if node.level and not node.module else (
                {node.module.split(".")[0]} if node.level else set())
        top = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                top |= rel_names(node)
        self.assertEqual(top & lazy, set())
        where = {}
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef):
                for node in ast.walk(fn):
                    if isinstance(node, ast.ImportFrom) and rel_names(node) & lazy:
                        where.setdefault(fn.name, set()).update(rel_names(node) & lazy)
        self.assertEqual(where, {"cmd_licence_prep": {"licence", "licence_config"},
                                 "cmd_licence": {"licence", "licence_config"}})
        graph = {f[:-3]: module_imports(os.path.join(ACTION, "wrapper", f))[1]
                 for f in os.listdir(os.path.join(ACTION, "wrapper")) if f.endswith(".py")}

        def closure(m, seen):
            for x in graph.get(m, ()):
                if x not in seen:
                    seen.add(x)
                    closure(x, seen)
            return seen
        reach = set()
        for m in top:
            reach |= closure(m, {m})
        self.assertEqual(reach & lazy, set(), sorted(reach))
        from wrapper import __main__ as entry, licence
        self.assertEqual(entry.LICENCE_CACHE_DIRNAME, licence.CACHE_DIRNAME)
        self.assertEqual(entry.KEY_STEPS, ("licence-prep", "licence"))

    def test_detector_imports_none_of_them(self):
        """The bundled detector (vendor/, read only) imports no clock, random or network module either."""
        bad = {}
        for d, _dirs, names in os.walk(os.path.join(ACTION, "vendor", "repogrant")):
            for n in names:
                if n.endswith(".py"):
                    absolute, _r, attrs, calls = module_imports(os.path.join(d, n))
                    b = forbidden(absolute) + sorted(attrs & FORBIDDEN_ATTRS) + sorted(calls & FORBIDDEN_CALLS)
                    if b:
                        bad[os.path.relpath(os.path.join(d, n), ACTION)] = b
        self.assertEqual(bad, {})


AUDIT_BOOT = r'''
import json, os, sys
log = os.environ["T8_AUDIT_LOG"]
events = []
WATCH = ("socket.", "http.", "urllib.", "ftplib.", "smtplib.", "time.sleep", "os.system", "subprocess.Popen")
NET = ("socket", "ssl", "http", "urllib.request", "random", "time", "datetime", "secrets", "threading")
LIC = ("wrapper.licence", "wrapper.licence_config", "wrapper.polar", "wrapper.licence_verify", "wrapper.licence_state")
def hook(ev, args):
    if ev.startswith(WATCH):
        events.append([ev, repr(args)[:200]])
    elif ev == "import" and (args[0] in NET or args[0].split(".")[0] in NET or args[0] in LIC):
        events.append(["import", args[0]])
sys.addaudithook(hook)
args = sys.argv[1:]
while args and args[0] in ("-E", "-s", "-X"):
    del args[:2 if args[0] == "-X" else 1]   # -X takes a value (utf8, as action.yml gives it)
assert args[:2] == ["-m", "wrapper"], args
sys.path[0] = os.getcwd()
sys.argv = ["wrapper"] + args[2:]
import atexit
def dump():
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"step": args[2], "events": events}) + "\n")
atexit.register(dump)
import runpy
runpy.run_module("wrapper", run_name="__main__", alter_sys=True)
'''


NOT_OUTSIDE_LICENCE = ("socket", "ssl", "http.client", "wrapper.licence", "wrapper.licence_config", "wrapper.polar")


def audit_shim():
    d = B1.tmp("rg-audit-")
    boot = os.path.join(d, "boot.py")
    with open(boot, "w", encoding="utf-8") as fh:
        fh.write(AUDIT_BOOT)
    shim = os.path.join(d, "py-audit")
    with open(shim, "w", encoding="utf-8") as fh:
        fh.write('#!/bin/bash\nexec %s -E -s -X utf8 %s "$@"\n' % (PY, boot))
    os.chmod(shim, 0o755)
    return d, shim


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class NetworkAuditAtRunTime(unittest.TestCase):
    """The init, select, detect, render and cleanup steps of the three modes, run with an audit hook (sys.addaudithook):
    no socket, HTTP or sleep event. Since the build-6 follow-up (RG J-85, BR-40: `licence` and `licence_config` are
    imported inside the licence steps only) none of these processes loads `socket`, `ssl` or `http.client`, nor the
    wrapper's `licence`, `licence_config` or `polar`. What the steps still load of the watched modules (through the
    standard library's own imports, e.g. subprocess -> threading) is recorded."""

    def test_audit(self):
        d, shim = audit_shim()
        ws = workspace()
        loaded, bad = {}, []
        for mode, inputs in MODES.items():
            log = os.path.join(d, mode + ".log")
            res = harness.run(shim, ws, "paid", NAME, inputs=dict(inputs), licence_key_given=True,
                              runner_temp=B1.tmp("rg-rt-"), extra_env={"T8_AUDIT_LOG": log})
            for step in ("init", "select", "detect", "render", "cleanup"):
                self.assertEqual(res["steps"][step]["rc"], 1 if (mode == "diff" and step == "render") else 0,
                                 (mode, step, res["steps"][step]["stderr"][-500:]))
            self.assertTrue(res["outputs"].get("report-path") or res["outputs"].get("diff-path")
                            or res["outputs"].get("org-path"))
            rows = [json.loads(x) for x in read(log).splitlines()]
            self.assertEqual([r["step"] for r in rows], ["init", "select", "detect", "render", "cleanup"])
            for r in rows:
                for ev, arg in r["events"]:
                    if ev == "import":
                        loaded.setdefault(r["step"], set()).add(arg)
                    elif ev == "subprocess.Popen" and r["step"] == "detect":
                        continue                                  # the detector itself (one per tree)
                    else:
                        bad.append((mode, r["step"], ev, arg))
        self.assertEqual(bad, [])
        MEASURED["audit_loaded_modules"] = {k: sorted(v) for k, v in sorted(loaded.items())}
        self.assertEqual({step: sorted(set(mods) & set(NOT_OUTSIDE_LICENCE)) for step, mods in loaded.items()
                          if set(mods) & set(NOT_OUTSIDE_LICENCE)}, {})
        self.assertEqual({step: sorted(m for m in mods if m.startswith("http")) for step, mods in loaded.items()
                          if any(m.startswith("http") for m in mods)}, {})

    def test_licence_steps_still_load_them(self):
        """The control: the same hook sees the licence steps (no key: nothing is sent) load polar and the network
        modules, so the absence above is not the hook missing them."""
        d, shim = audit_shim()
        work, rt = B1.tmp("rg-audit-work-"), B1.tmp("rg-audit-rt-")
        log = os.path.join(d, "licence.log")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RG_", "GITHUB_", "RUNNER_"))}
        env.update({"T8_AUDIT_LOG": log, "RUNNER_TEMP": rt, "GITHUB_OUTPUT": os.path.join(d, "output")})
        for step in ("licence-prep", "licence"):
            p = subprocess.run([shim, "-E", "-s", "-X", "utf8", "-m", "wrapper", step, "--work", work], cwd=ACTION, env=env,
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr[-500:])
        rows = [json.loads(x) for x in read(log).splitlines()]
        self.assertEqual([r["step"] for r in rows], ["licence-prep", "licence"])
        for r in rows:
            mods = {arg for ev, arg in r["events"] if ev == "import"}
            self.assertLessEqual(set(NOT_OUTSIDE_LICENCE), mods, r["step"])
            self.assertEqual([e for e in r["events"] if e[0] != "import"], [], r["step"])
        self.assertEqual(LS.validate(json.loads(read(os.path.join(work, "licence.json"))))["state"], "FREE_NO_KEY")


# ------------------------------------------------------------------------------------------------ U-9
def action_copy_plain():
    """A copy of action/ without tests and caches (so that other Pythons do not write __pycache__ into vendor/)."""
    d = os.path.join(B1.tmp("rg-action-v-"), "action")
    shutil.copytree(ACTION, d, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    return d


def version_of(py):
    return subprocess.run([py, "-c", "import sys; print(sys.version.split()[0])"], capture_output=True, text=True,
                          check=True).stdout.strip()


@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class PythonVersions(unittest.TestCase):
    """U-9: the detector's output and the derived outputs (SARIF, JUnit, diff.json, org.json, reports/, the summary
    body, the annotations) on each Python of 3.11 / 3.12 / 3.13 found on this machine. A version that is not installed
    is recorded as not measured (nothing is installed)."""

    @classmethod
    def setUpClass(cls):
        cls.present = {v: p for v, p in PYS.items() if p}
        MEASURED["python_versions"] = {v: (version_of(p) if p else "not measured (not installed)")
                                       for v, p in PYS.items()}
        cls.action = action_copy_plain()
        cls.ws = workspace()
        cls.corpus_root = B1.tmp("rg-corpus-v-")
        cls.corpus = corpus.org(cls.corpus_root, n=30, max_files=300)
        cls.big = B1.tmp("rg-big-v-")
        corpus.big_tree(cls.big, 1500)
        cls.pair = B1.tmp("rg-pair-v-")
        corpus.diff_pair(cls.pair, 800)
        for d in (cls.big, os.path.join(cls.pair, "base"), os.path.join(cls.pair, "head")):
            trees.write(d, {}, plant=True)

    def setUp(self):
        if len(self.present) < 2:
            self.skipTest("fewer than two of %s installed" % (VERSIONS,))

    def test_detector_output(self):
        cases = [(os.path.join(self.ws, d), d) for d in ["base", "head"] + sorted(ORG)]
        cases += [(os.path.join(self.corpus_root, n), n) for n in self.corpus["names"]]
        cases += [(self.big, NAME), (os.path.join(self.pair, "base"), NAME), (os.path.join(self.pair, "head"), NAME)]
        if ref_dir() is None:
            self.skipTest(B1.NEEDS_EXPORT)
        differ = []
        for tree, name in cases:
            outs = {v: cli(tree, name, p) for v, p in self.present.items()}
            if len(set(outs.values())) != 1:
                differ.append(name)
        self.assertEqual(differ, [])
        MEASURED["u9_detector_trees"] = len(cases)

    def test_derived_outputs(self):
        runs = [("scan", self.ws, MODES["scan"]), ("diff", self.ws, MODES["diff"]), ("org", self.ws, MODES["org"]),
                ("scan-big", self.big, {}),
                ("diff-big", self.pair, {"mode": "diff", "base-path": "base", "head-path": "head",
                                         "keep-reports": "true"}),
                ("org-30", self.corpus_root, {"mode": "org", "repos": "\n".join(self.corpus["names"])})]
        differ, record, notes = [], {}, {}
        for label, ws, inputs in runs:
            got = {}
            for v, p in self.present.items():
                res = harness.run(p, ws, "paid", NAME, inputs=dict(inputs), action_dir=self.action,
                                  runner_temp=B1.tmp("rg-rt-v-"))
                files = out_files(res)
                self.assertTrue(files, (label, v, res["steps"]))
                anns = [a for a in res["annotations"] if not PIN_NOTE.search(a["message"])]
                notes.setdefault(v, set()).update(a["message"] for a in res["annotations"]
                                                  if PIN_NOTE.search(a["message"]))
                got[v] = (json.dumps({k: sha(x) for k, x in sorted(files.items())}),
                          without_pin_note(split_summary(res["summary"])[1]),
                          json.dumps(anns, sort_keys=True, ensure_ascii=False),
                          tuple(res["steps"][s]["rc"] for s in ("init", "select", "detect", "render", "cleanup")))
            if len(set(got.values())) != 1:
                differ.append([label] + [i for i in range(4) if len({g[i] for g in got.values()}) != 1])
            record[label] = {k: v[:16] for k, v in json.loads(next(iter(got.values()))[0]).items()}
        self.assertEqual(differ, [])
        self.assertEqual(notes.get("3.12", set()), set())
        MEASURED["u9_derived"] = {"versions": sorted(self.present), "runs": record,
                                  "pin_note": {k: sorted(v) for k, v in sorted(notes.items())}}

    def test_on_error_fail_on_another_version(self):
        """Recorded, not judged: the render step's exit code with paid `on-error: fail` on each Python (the pin note
        is recorded as an internal error of `python`; on GitHub, setup-python gives 3.12)."""
        out = {}
        for v, p in self.present.items():
            res = harness.run(p, self.ws, "paid", NAME, inputs={"path": "head", "on-error": "fail"},
                              action_dir=self.action, runner_temp=B1.tmp("rg-rt-v-"))
            out[v] = res["steps"]["render"]["rc"]
        self.assertEqual(out.get("3.12"), 0)
        MEASURED["u9_on_error_fail_render_exit"] = out


# ------------------------------------------------------------------------------------------------ key leak (last)
@unittest.skipUnless(PY, "python3.12 is required (R-1)")
class ZZNoKeyLeakAllModes(unittest.TestCase):
    """Build 3's key-leak scan, widened to the diff and org runs: the key (sentinel) and the fake customer data are
    nowhere in what this module's runs produced (summaries, annotations, stdout, stderr, outputs, the work directory,
    the cache directory and store, RUNNER_TEMP with out-dir, the Action copies), nor in any file under the temporary
    directory changed during this module's run."""

    def test_zz_no_key_anywhere(self):
        matrix()
        modes = {}
        for rep in _RUNS:
            m = rep["outputs"].get("org-path") and "org" or rep["outputs"].get("diff-path") and "diff" or "scan"
            modes[m] = modes.get(m, 0) + 1
        self.assertEqual(set(modes), {"scan", "diff", "org"})
        needles = [F.SENTINEL.encode(), F.EMAIL.encode(), F.CUSTOMER_NAME.encode()]
        found, scanned, roots = [], [0], set()

        def check(where, data):
            scanned[0] += 1
            for n in needles:
                if n in data:
                    found.append((where, n[:12]))

        for rep in _RUNS:
            visible = {k: rep.get(k) for k in ("summary", "annotations", "stdout", "steps", "outputs", "step_outputs",
                                               "cache_events", "notes")}
            check("report", json.dumps(visible, ensure_ascii=False).encode("utf-8"))
            for k in ("work_snapshot", "cache_dir_snapshot", "cache_store", "runner_temp", "action_dir", "_ws"):
                if rep.get(k):
                    roots.add(rep[k])
        roots.add(ACTION)
        for root in roots:
            for d, dirs, files in os.walk(root):
                if os.path.realpath(root) == os.path.realpath(ACTION):
                    dirs[:] = [x for x in dirs if x != "tests"]
                for f in files:
                    p = os.path.join(d, f)
                    if os.path.isfile(p) and not os.path.islink(p):
                        check(p, read(p, "rb"))
        for d, _, files in os.walk(tempfile.gettempdir()):
            for f in files:
                p = os.path.join(d, f)
                try:
                    if os.path.islink(p) or not os.path.isfile(p) or os.path.getmtime(p) < _START - 1 \
                            or os.path.getsize(p) > 64 << 20:
                        continue
                    check(p, read(p, "rb"))
                except OSError:
                    continue
        self.assertEqual(found, [])
        MEASURED["leak_scan"] = {"runs": len(_RUNS), "runs_by_mode": modes, "files_and_blobs_scanned": scanned[0],
                                 "hits": len(found)}


if __name__ == "__main__":
    unittest.main()
