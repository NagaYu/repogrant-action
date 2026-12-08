"""Step ③ detect (BUSINESS-PHASE1-DESIGN.md §1.1 ③, §1.3).

Runs the bundled detector as a separate process:

  <python> -E -s -X utf8 -c <LAUNCHER> check <tree> --name=<name>        (working directory: vendor/)

  LAUNCHER does what `-m repogrant` does, with stdout's newline set to LF first:

    import sys, os; sys.path[0] = os.getcwd(); sys.stdout.reconfigure(newline=chr(10)); import runpy;
    runpy.run_module('repogrant', run_name='__main__', alter_sys=True)

  so the parsed arguments, sys.path[0] (vendor/, absolute) and sys.argv[0] are those of
  `python -E -s -m repogrant check <tree> --name=<name>` (the published CLI's form), and the vendored
  repogrant/__main__.py runs unchanged.

  * The arguments are the tree's path and --name only. No --strict (its exit code is not used), no --out: the
    verdict is the process's standard output, kept byte for byte, which is what the published CLI prints (I-1, J-8).
  * `--name=<name>` is the one-argument form of `--name <name>`; argparse gives the detector the same value, and it
    stays a value even if it starts with '-' (J-9).
  * The working directory is vendor/, so LAUNCHER (like `-m`) puts vendor/ (and not the input tree) first on
    sys.path, as an absolute path set before anything is imported from sys.path; -E ignores
    PYTHON* variables and -s the user site directory. The input tree is only an argument: nothing in it is ever on
    sys.path (§1.3; checked by the tests with a planted json.py). `-I` cannot be used (it implies -P, which would
    drop vendor/ from sys.path).
  * Nothing about the tier or the licence reaches the detector: no argument, and the action's own environment
    variables (RG_*, REPOGRANT_*) are removed from the child's environment.
  * -X utf8 and LF (BR-59, measured on GitHub's Windows runner, BUSINESS-VERIFY-3RUNNER.md §4 A, B): -E ignores
    PYTHONUTF8 / PYTHONIOENCODING, so on Windows the detector's piped stdout was the code page (cp1252) in text mode.
    Every verdict holds a fixed U+2026, which cp1252 writes as 0x85 (not UTF-8), so render discarded every verdict;
    a verdict with a character outside cp1252 (U+2192, Japanese) made the detector fail with UnicodeEncodeError. Every
    verdict also had CRLF line endings. UTF-8 mode (-X utf8, not affected by -E, and not inherited from the wrapper's
    own process) makes stdout UTF-8, and LAUNCHER sets its newline to LF before the detector is imported. The
    detector (vendor/) is unchanged and prints the same text: its stdout bytes are the same on every runner and equal
    to the published CLI's on Linux and macOS (the published CLI run directly on Windows still prints cp1252 and
    CRLF). Path separators in the verdict are the detector's own (os.path) and are not changed here.
"""
import os
import subprocess
import sys


def child_env(environ):
    return {k: v for k, v in environ.items() if not (k.startswith("RG_") or k.startswith("REPOGRANT_"))}


# One line, no double quotes (Windows command-line quoting). Before runpy it imports nothing but `sys` and `os`, which
# the interpreter has already loaded at startup (nothing is looked up on sys.path for them).
LAUNCHER = ("import sys, os; sys.path[0] = os.getcwd(); sys.stdout.reconfigure(newline=chr(10)); "
            "import runpy; runpy.run_module('repogrant', run_name='__main__', alter_sys=True)")


def command(python, tree, name):
    return [python, "-E", "-s", "-X", "utf8", "-c", LAUNCHER, "check", tree, "--name=" + name]


def run(vendor_dir, tree, name, out, python=None, environ=None):
    """Returns (ok, message). On success the detector's stdout bytes are in `out`."""
    cmd = command(python or sys.executable, tree, name)
    try:
        p = subprocess.run(cmd, cwd=vendor_dir, env=child_env(environ if environ is not None else os.environ),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        return False, "detector could not be started (%s)" % type(e).__name__
    if p.returncode != 0:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        return False, "detector exited with %d: %s" % (p.returncode, tail[0][:300])
    if not p.stdout:
        return False, "detector printed no verdict"
    tmp = out + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(p.stdout)
    os.replace(tmp, out)
    return True, None
