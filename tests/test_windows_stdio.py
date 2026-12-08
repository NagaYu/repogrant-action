"""BR-59: the Windows encoding defect measured by BR-58 (BUSINESS-VERIFY-3RUNNER.md §4) and its fix in the wrapper.

On GitHub's Windows runner, Python started as `-E -s` has piped stdout in the code page (cp1252) and in text mode
(CRLF), and text files opened without `newline=` are written with CRLF. BR-58 measured, on every case tree:
  A  the detector's stdout in cp1252: the fixed U+2026 of every verdict became byte 0x85, render discarded every
     verdict ("not a report_version 1.0 JSON document"); U+2192 or Japanese made the detector fail
     (UnicodeEncodeError);
  B  CRLF in the verdict even with -X utf8;
  D  the wrapper's own stdout in cp1252: an annotation with `.env.本番` made render fail.
(C, the path separator inside the verdict, is the detector's own and is not changed.)

The fix (wrapper only, vendor/ unchanged): -X utf8 on every Python step of action.yml and on the detector
(wrapper/detect.py), stdout set to LF in the detector (detect.LAUNCHER) and in the wrapper (wrapper/__main__.py), and
LF for the wrapper's JSON and text files (workdir.write_json, gh.set_output, gh.append_summary). The licence cache
record (licence.write_record) is not an output and is not changed.

These tests run the wrapper's steps through a stand-in for the Windows interpreter (`win-python`, below): the real
python3.12 with stdout / stderr set to cp1252 and CRLF, or to UTF-8 and CRLF when `-X utf8` is given, and `open`
writing CRLF unless `newline=` is given. It is passed as RG_PY, with the flags action.yml gives (read from action.yml),
and it is also what the wrapper starts the detector with (sys.executable). The control shows that it reproduces what
BR-58 measured on the runner for the Action as it was before the fix; the tests then require every byte the Action
writes (stdout, outputs, summary, work files, paid out-dir files) to be the bytes of a normal run. A copy of the
Action with one part of the fix taken out (MUTATIONS) makes at least one of these tests fail (the mutation check of
BR-59, recorded in BUSINESS-VERIFY-3RUNNER-FIX.md).

Nothing here needs files outside action/: the trees are written by the tests. Needs bash (the stand-in is a script).
"""
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import test_build1 as B1  # noqa: E402
import trees  # noqa: E402
from wrapper import detect  # noqa: E402

PY = B1.PY
BASH = shutil.which("bash")
NAME = B1.NAME
GIT = {".git/HEAD": "ref: refs/heads/main\n"}

# The synthetic trees of BR-58 (cases u-*), plus an ASCII-only tree: its verdict has only the fixed U+2026.
TREES = {
    "ascii": dict(GIT, **{".claude/settings.json": '{"permissions": {"allow": ["Bash(*)"]}}\n'}),
    "hook-ja-arrow": dict(GIT, **{".claude/settings.json":
                                  '{"hooks": {"SessionStart": [{"hooks": [{"type": "command", '
                                  '"command": "echo 準備完了 → 次へ"}]}]}}\n'}),
    "mcp-emdash": dict(GIT, **{".mcp.json": '{"mcpServers": {"docs—mcp": {"command": "npx", '
                                            '"args": ["-y", "docs-mcp"]}}}\n'}),
    "secret-ja": dict(GIT, **{".env.本番": "TOKEN=not-a-real-secret\n", "README.md": "# App\n"}),
    "clean-ja": {"CLAUDE.md": "# 説明\n\nこのリポジトリ → テスト用 — 検出なし。\n"},     # no .git, as u-clean-ja
}
DETECTION = ("ascii", "hook-ja-arrow", "mcp-emdash", "secret-ja")

WIN_BOOT = r'''
import builtins, io, os, sys
SHIM, UTF8 = sys.argv[1], sys.argv[2] == "1"
ENC = "utf-8" if UTF8 else "cp1252"
# GitHub's Windows runner: piped stdio in the code page (UTF-8 under -X utf8) and in text mode (CRLF)
sys.stdout.reconfigure(encoding=ENC, errors="surrogateescape" if UTF8 else "strict", newline="\r\n")
sys.stderr.reconfigure(encoding=ENC, errors="backslashreplace", newline="\r\n")
_open = io.open


def _win_open(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None, closefd=True, opener=None):
    if "b" not in mode:                       # text files: the code page, and CRLF when written without newline=
        if encoding is None:
            encoding = ENC
        if newline is None and any(c in mode for c in "wax"):
            newline = "\r\n"
    return _open(file, mode, buffering, encoding, errors, newline, closefd, opener)


builtins.open = _win_open
sys.executable = SHIM                         # the detector, started with sys.executable, runs here too
args = sys.argv[3:]
if args[:1] == ["-c"]:
    sys.argv = ["-c"] + args[2:]
    sys.path[0] = ""
    exec(compile(args[1], "<string>", "exec"), {"__name__": "__main__", "__builtins__": builtins})
elif args[:1] == ["-m"]:
    sys.argv = [args[1]] + args[2:]
    sys.path[0] = os.getcwd()
    import runpy
    runpy.run_module(args[1], run_name="__main__", alter_sys=True)
else:
    raise SystemExit("win-python: only -c and -m are emulated")
'''

WIN_SHIM = r'''#!/bin/bash
flags=(-B)
utf8=0
while [ $# -gt 0 ]; do
  case "$1" in
    -E|-s|-B) flags+=("$1"); shift;;
    -X) flags+=("$1" "$2"); [ "$2" = utf8 ] && utf8=1; shift 2;;
    *) break;;
  esac
done
exec "%(py)s" "${flags[@]}" "%(boot)s" "%(shim)s" "$utf8" "$@"
'''

_WIN = {}


def tearDownModule():
    B1.tearDownModule()


def win_python():
    if "path" not in _WIN:
        d = B1.tmp("rg-winpy-")
        boot, shim = os.path.join(d, "boot.py"), os.path.join(d, "win-python")
        with open(boot, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(WIN_BOOT)
        with open(shim, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(WIN_SHIM % {"py": PY, "boot": boot, "shim": shim})
        os.chmod(shim, 0o755)
        _WIN["path"] = shim
    return _WIN["path"]


# Each part of the fix, as a text change that takes it out (old text -> text before the fix, expected count).
MUTATIONS = {
    "M0-detector-as-before": [("wrapper/detect.py",
                               '[python, "-E", "-s", "-X", "utf8", "-c", LAUNCHER, "check", tree, "--name=" + name]',
                               '[python, "-E", "-s", "-m", "repogrant", "check", tree, "--name=" + name]', 1)],
    "M1-detector-utf8": [("wrapper/detect.py", '"-E", "-s", "-X", "utf8", "-c", LAUNCHER', '"-E", "-s", "-c", LAUNCHER',
                          1)],
    "M2-detector-lf": [("wrapper/detect.py",
                        'LAUNCHER = ("import sys, os; sys.path[0] = os.getcwd(); sys.stdout.reconfigure(newline=chr(10)); "',
                        'LAUNCHER = ("import sys, os; sys.path[0] = os.getcwd(); "', 1)],
    "M3-action-yml-utf8": [("action.yml", '"$RG_PY" -E -s -X utf8 -m wrapper', '"$RG_PY" -E -s -m wrapper', 7)],
    "M4-wrapper-stdout-lf": [("wrapper/__main__.py", '    sys.stdout.reconfigure(newline="\\n")\n', "", 1)],
    "M5-write-json-lf": [("wrapper/workdir.py", 'open(tmp, "w", encoding="utf-8", newline="\\n")',
                          'open(tmp, "w", encoding="utf-8")', 1)],
    "M6-set-output-lf": [("wrapper/gh.py", 'open(path, "a", encoding="utf-8", newline="\\n") as fh:   # LF on every '
                                           'runner (BR-59)\n        fh.write("%s=%s\\n"',
                          'open(path, "a", encoding="utf-8") as fh:\n        fh.write("%s=%s\\n"', 1)],
    "M7-summary-lf": [("wrapper/gh.py", 'open(path, "a", encoding="utf-8", newline="\\n") as fh:   # LF on every '
                                        'runner (BR-59)\n        fh.write(text)',
                       'open(path, "a", encoding="utf-8") as fh:\n        fh.write(text)', 1)],
}
BEFORE_FIX = ("M0-detector-as-before", "M3-action-yml-utf8", "M4-wrapper-stdout-lf", "M5-write-json-lf",
              "M6-set-output-lf", "M7-summary-lf")


def mutate(action_dir, names):
    """Applies the named MUTATIONS to the Action at action_dir (a copy)."""
    for name in names:
        for rel, old, new, count in MUTATIONS[name]:
            p = os.path.join(action_dir, *rel.split("/"))
            with open(p, encoding="utf-8", newline="") as fh:
                text = fh.read()
            if text.count(old) != count:
                raise AssertionError("%s: %r found %d times in %s, not %d" % (name, old, text.count(old), rel, count))
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(text.replace(old, new))


def action_copy(names):
    d = os.path.join(B1.tmp("rg-win-action-"), "action")
    shutil.copytree(ACTION, d, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    mutate(d, names)
    return d


STEP_FLAGS = re.compile(r'"\$RG_PY" (.+?) -m wrapper ')


def action_flags(action_dir):
    """The interpreter flags of action.yml's Python steps (all seven the same)."""
    with open(os.path.join(action_dir, "action.yml"), encoding="utf-8") as fh:
        found = STEP_FLAGS.findall(fh.read())
    if len(found) != 7 or len(set(found)) != 1:
        raise AssertionError("action.yml's Python steps: %r" % found)
    return found[0].split()


def run_action(python, files, tier="free", action_dir=ACTION):
    """action.yml's steps (the licence steps with no key in the free tier; select, detect, render, cleanup), run with
    `python` and action.yml's flags. Returns every byte the run wrote, with the temporary root replaced by ROOT:
    per step its exit code, stdout, stderr, GITHUB_OUTPUT and summary; the work directory's files after each step;
    the paid out-dir's files."""
    root = B1.tmp("rg-win-run-")
    ws, rt = os.path.join(root, "ws"), os.path.join(root, "rt")
    trees.write(ws, files, plant=False)
    work = os.path.join(rt, "repogrant.work")
    os.makedirs(work)
    flags = action_flags(action_dir)
    base = {k: v for k, v in os.environ.items() if not k.startswith(("RG_", "GITHUB_", "RUNNER_", "PYTHON"))}
    base.update(GITHUB_WORKSPACE=ws, RUNNER_TEMP=rt, RG_PY=python, RG_ACTION_PATH=action_dir, RG_WORK=work)
    inputs = {v: "" for v in ("RG_MODE", "RG_PATH", "RG_BASE_PATH", "RG_HEAD_PATH", "RG_REPOS", "RG_REPOS_FILE",
                              "RG_MAX_REPOS", "RG_FAIL_ON", "RG_FAIL_ON_SEVERITY", "RG_FAIL_ON_JUDGEABILITY_LOSS",
                              "RG_OUT_DIR", "RG_KEEP_REPORTS", "RG_ON_LICENCE_LOSS", "RG_ON_ERROR")}
    steps = ["init"] + (["licence-prep", "licence"] if tier == "free" else []) + ["select", "detect", "render",
                                                                                  "cleanup"]
    res, outs = {}, {}

    def norm(data):
        for r in (os.path.realpath(root), root):
            data = data.replace(r.encode("utf-8"), b"ROOT")
        return data
    for step in steps:
        d = os.path.join(root, "step-" + step)
        os.makedirs(d)
        env = dict(base, GITHUB_OUTPUT=os.path.join(d, "output"), GITHUB_STEP_SUMMARY=os.path.join(d, "summary"))
        argv = [step, "--work", work]
        if step in ("licence-prep", "licence"):
            env.update(RG_LICENCE_KEY="", RG_CACHE_PATH=outs.get("cache-path", ""), RG_CACHE_HIT="")
        if step in ("select", "render"):
            argv += ["--tier", outs.get("tier") or tier]
            env.update(RG_NAME=NAME)
        if step == "select":
            env.update(inputs)
        if step == "render":
            env.update(RG_EVENT_NAME="push", RG_PR_HEAD_REPO="")
        if step == "cleanup":
            env.update(RG_CACHE_PATH=outs.get("cache-path", ""))
        p = subprocess.run([python] + flags + ["-m", "wrapper"] + argv, cwd=action_dir, env=env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        rec = {"rc": p.returncode, "stdout": norm(p.stdout), "stderr": norm(p.stderr)}
        for f in ("output", "summary"):
            fp = os.path.join(d, f)
            if os.path.exists(fp):
                with open(fp, "rb") as fh:
                    rec[f] = norm(fh.read())
        for line in rec.get("output", b"").decode("utf-8", "replace").split("\n"):
            if "=" in line:
                k, v = line.split("=", 1)
                outs[k] = v[:-1] if v.endswith("\r") else v     # the runner drops a CR before LF (BR-58 §2.3)
        if os.path.isdir(work):
            for n in sorted(os.listdir(work)):
                with open(os.path.join(work, n), "rb") as fh:
                    rec["work/" + n] = norm(fh.read())
        res[step] = rec
    out_dir = os.path.join(rt, "repogrant-out")
    if os.path.isdir(out_dir):
        for n in sorted(os.listdir(out_dir)):
            with open(os.path.join(out_dir, n), "rb") as fh:
                res["out/" + n] = norm(fh.read())
    return res


def annotations(res, kind=None):
    lines = [x for x in b"\n".join(r["stdout"] for k, r in res.items() if not k.startswith("out/")).split(b"\n")
             if x.startswith(b"::")]
    if kind == "internal":
        return [x for x in lines if b"internal error in " in x]      # "RepoGrant internal error in <step>: ..." too
    if kind == "finding":
        return [x for x in lines if x.startswith((b"::warning file=", b"::error file=", b"::notice file="))
                or (b"title=RepoGrant R" in x)]
    return lines


@unittest.skipUnless(PY and BASH, "python3.12 and bash are required")
class WindowsStdio(unittest.TestCase):
    maxDiff = 4000

    @classmethod
    def setUpClass(cls):
        cls.normal = {name: run_action(PY, files) for name, files in TREES.items()}

    def test_detector_is_started_in_utf8_mode_with_lf_stdout(self):
        cmd = detect.command("python", "<tree>", "<name>")
        self.assertEqual(cmd[:7] + cmd[7:], ["python", "-E", "-s", "-X", "utf8", "-c", detect.LAUNCHER, "check",
                                             "<tree>", "--name=<name>"])
        # vendor/ (absolute) first on sys.path and stdout LF, both before anything is imported from sys.path
        self.assertTrue(detect.LAUNCHER.startswith(
            "import sys, os; sys.path[0] = os.getcwd(); sys.stdout.reconfigure(newline=chr(10)); import runpy; "),
            detect.LAUNCHER)
        self.assertNotIn('"', detect.LAUNCHER)

    def test_every_python_step_of_action_yml_is_utf8_mode(self):
        self.assertEqual(action_flags(ACTION), ["-E", "-s", "-X", "utf8"])

    def test_launcher_equals_dash_m(self):
        """The launcher gives the stdout, stderr and exit code of `-m repogrant` (here, not on Windows)."""
        root = B1.tmp("rg-win-dashm-")
        cases = []
        for name in ("ascii", "hook-ja-arrow", "secret-ja"):
            cases.append(trees.write(os.path.join(root, name), TREES[name], plant=True))
        cases.append(os.path.join(root, "missing"))
        for tree in cases:
            with self.subTest(tree=os.path.basename(tree)):
                a = subprocess.run([PY, "-B", "-E", "-s", "-m", "repogrant", "check", tree, "--name=" + NAME],
                                   cwd=B1.VENDOR, capture_output=True)
                cmd = detect.command(PY, tree, NAME)
                b = subprocess.run([cmd[0], "-B"] + cmd[1:], cwd=B1.VENDOR, capture_output=True,
                                   env=detect.child_env(os.environ))
                self.assertEqual((b.returncode, b.stdout, b.stderr), (a.returncode, a.stdout, a.stderr))
                self.assertEqual(trees.imported_markers(tree) if os.path.isdir(tree) else [], [])

    def test_control_reproduces_br58(self):
        """The Action as it was before the fix, run through win-python: the symptoms BR-58 measured on the Windows
        runner. Run normally, the same Action writes exactly the bytes of the fixed one (the fix changes nothing on
        Linux or macOS)."""
        before = action_copy(BEFORE_FIX)
        win = win_python()
        for name in TREES:
            with self.subTest(tree=name):
                self.assertEqual(run_action(PY, TREES[name], action_dir=before), self.normal[name])
        res = run_action(win, TREES["ascii"], action_dir=before)
        self.assertIn(b"\x85", res["detect"]["work/report.json"])            # U+2026 as cp1252
        self.assertIn(b"\r\n", res["detect"]["work/report.json"])            # text mode
        self.assertEqual(annotations(res, "finding"), [])
        self.assertIn(b"internal error in render: the verdict is not a report_version 1.0 JSON document",
                      b"".join(annotations(res, "internal")))
        self.assertEqual(res["render"]["rc"], 0)                              # silent: the step passes
        self.assertIn(b"\r\n", res["licence"]["work/licence.json"])
        self.assertIn(b"\r\n", res["licence"]["output"])
        for name in ("hook-ja-arrow", "secret-ja"):
            with self.subTest(tree=name):
                res = run_action(win, TREES[name], action_dir=before)
                self.assertNotIn("work/report.json", res["detect"])
                self.assertIn(b"internal error in detect: detector exited with 1: UnicodeEncodeError",
                              b"".join(annotations(res, "internal")))
                self.assertEqual(annotations(res, "finding"), [])

    def test_control_render_output_cp1252(self):
        """D: the detector fixed but the wrapper's steps without -X utf8 (action.yml as before): render cannot write
        the annotation that quotes `.env.本番`."""
        res = run_action(win_python(), TREES["secret-ja"], action_dir=action_copy(["M3-action-yml-utf8"]))
        self.assertIn(b"UnicodeEncodeError", b"".join(annotations(res, "internal")) + res["render"]["stderr"])
        self.assertLess(len(annotations(res, "finding")), len(annotations(self.normal["secret-ja"], "finding")))

    def test_free_tier_under_windows_stdio_equals_a_normal_run(self):
        """Every byte of the free tier's run (each step's stdout, outputs and summary, licence.json, the verdict
        handed from detect to render) under win-python equals a normal run, for every tree."""
        win = win_python()
        for name in TREES:
            with self.subTest(tree=name):
                normal = self.normal[name]
                findings = annotations(normal, "finding")
                self.assertEqual(bool(findings), name in DETECTION, findings)
                self.assertEqual(annotations(normal, "internal"), [])
                self.assertIn("work/report.json", normal["detect"])
                self.assertEqual(run_action(win, TREES[name]), normal)

    def test_paid_outputs_under_windows_stdio_equal_a_normal_run(self):
        """The paid tier (no licence step; the tier given as action.yml's render would get it): report.json,
        repogrant.sarif and junit.xml in out-dir are the bytes of a normal run (BR-58 §6: not measured on Windows)."""
        win = win_python()
        for name in ("ascii", "hook-ja-arrow", "secret-ja"):
            with self.subTest(tree=name):
                normal = run_action(PY, TREES[name], tier="paid")
                self.assertEqual(sorted(k for k in normal if k.startswith("out/")),
                                 ["out/junit.xml", "out/repogrant.sarif", "out/report.json"])
                self.assertEqual(normal["out/report.json"], normal["detect"]["work/report.json"])
                self.assertEqual(run_action(win, TREES[name], tier="paid"), normal)


if __name__ == "__main__":
    unittest.main()
