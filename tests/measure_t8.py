"""Build 6 measurement (T-8, U-11; and U-9 on the large corpora). Not a test module (unittest discover does not pick
it up): it records wall times and byte comparisons and judges nothing. No threshold.

  python3.12 action/tests/measure_t8.py --out measured.json [--repeat 3] [--keep DIR]

What it runs (on this machine; the corpora are tests/corpus.py's, generated into a temporary directory):
  org-100     100 synthetic clones (mixed surfaces, log-normal file counts): paid `mode: org` through action.yml
              (fake Polar on 127.0.0.1, as the tests), through the wrapper's entry directly on each Python found, and
              the published CLI alone on each repository in turn (the detector's share of the time).
  scan-big    one tree of about 5,000 files and one of about 20,000: paid and free `scan` through action.yml, the entry
              on each Python, the CLI alone.
  diff-big    a base / head pair of about 5,000 files each: paid `mode: diff` (keep-reports) through action.yml, the
              entry on each Python.
For each Python of 3.11 / 3.12 / 3.13 found (none is installed), the out-dir files of the entry runs are compared
byte for byte. Times are time.monotonic() around one whole run (init to cleanup), repeated --repeat times; all
values are written, none is summarised away.
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ACTION)

import corpus  # noqa: E402
import harness  # noqa: E402
import licence_harness as H  # noqa: E402
import run_local  # noqa: E402
import test_build1 as B1  # noqa: E402

VERSIONS = ("3.11", "3.12", "3.13")
NAME = "acme/demo"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def out_files(runner_temp):
    root = os.path.join(runner_temp, "repogrant-out")
    out = {}
    for d, _dirs, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root).replace(os.sep, "/")] = sha(fh.read())
    return dict(sorted(out.items()))


def timed(fn, repeat):
    secs, last = [], None
    for _ in range(repeat):
        t0 = time.monotonic()
        last = fn()
        secs.append(round(time.monotonic() - t0, 2))
    return secs, last


def version_of(py):
    return subprocess.run([py, "-c", "import sys; print(sys.version.split()[0])"], capture_output=True, text=True,
                          check=True).stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--keep", help="generate the corpora here and keep them")
    a = ap.parse_args()
    pys = {v: shutil.which("python" + v) for v in VERSIONS}
    present = {v: p for v, p in pys.items() if p}
    py = present.get("3.12")
    if not py:
        sys.exit("python3.12 is required")
    root = a.keep or tempfile.mkdtemp(prefix="rg-measure-t8-")
    os.makedirs(root, exist_ok=True)
    res = {"machine": {"platform": platform.platform(), "machine": platform.machine(), "cpus": os.cpu_count(),
                       "python": {v: (version_of(p) if p else "not measured (not installed)") for v, p in pys.items()}},
           "repeat": a.repeat, "corpora": {}, "runs": {}, "u9": {}}
    # copy of the Action without tests and caches: other Pythons must not write __pycache__ into action/vendor/
    plain = os.path.join(tempfile.mkdtemp(prefix="rg-measure-action-"), "action")
    shutil.copytree(ACTION, plain, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    cli_dir = B1.reference_cli_dir()

    # ---------------------------------------------------------------------------------------------- corpora
    t0 = time.monotonic()
    org_root = os.path.join(root, "org")
    res["corpora"]["org-100"] = corpus.org(org_root, n=100)
    big5 = os.path.join(root, "big-5000")
    res["corpora"]["scan-big-5000"] = corpus.big_tree(big5, 5000)
    big20 = os.path.join(root, "big-20000")
    res["corpora"]["scan-big-20000"] = corpus.big_tree(big20, 20000)
    pair = os.path.join(root, "pair-5000")
    res["corpora"]["diff-big-5000"] = corpus.diff_pair(pair, 5000)
    for k, d in (("scan-big-5000", big5), ("scan-big-20000", big20)):
        res["corpora"][k]["files_on_disk"] = corpus.count_files(d)
    res["corpora"]["generation_seconds"] = round(time.monotonic() - t0, 1)
    names = res["corpora"]["org-100"]["names"]
    org_in = {"mode": "org", "repos": "\n".join(names)}
    diff_in = {"mode": "diff", "base-path": "base", "head-path": "head", "keep-reports": "true"}

    def action_yml(ws, inputs, paid=True):
        def go():
            args = H.scenario("paid-measure") if paid else {}
            rep = run_local.run(ws, py, dict(inputs), **args)
            assert rep["exit_code"] in (0, 1), rep["steps"]
            return rep
        return go

    def entry(p, ws, inputs):
        def go():
            rt = tempfile.mkdtemp(prefix="rg-measure-rt-")
            r = harness.run(p, ws, "paid", NAME, inputs=dict(inputs), action_dir=plain, runner_temp=rt)
            files = out_files(rt)
            shutil.rmtree(rt, ignore_errors=True)
            return {"rc": [r["steps"][s]["rc"] for s in ("init", "select", "detect", "render", "cleanup")],
                    "files": files, "summary_bytes": len(r["summary"].encode("utf-8"))}
        return go

    def cli_all(p, trees_and_names):
        def go():
            outs = []
            for tree, name in trees_and_names:
                rc, out = harness.cli(p, cli_dir, tree, name)
                outs.append(sha(out))
            return outs
        return go

    def record(label, secs, extra=None):
        res["runs"][label] = dict({"seconds": secs}, **(extra or {}))
        print("%-40s %s" % (label, secs), flush=True)

    # ---------------------------------------------------------------------------------------------- action.yml (3.12)
    for label, ws, inputs, paid in (("org-100 action.yml paid", org_root, org_in, True),
                                    ("scan-big-5000 action.yml paid", big5, {}, True),
                                    ("scan-big-5000 action.yml free", big5, {}, False),
                                    ("scan-big-20000 action.yml paid", big20, {}, True),
                                    ("scan-big-20000 action.yml free", big20, {}, False),
                                    ("diff-big-5000 action.yml paid", pair, diff_in, True)):
        secs, rep = timed(action_yml(ws, inputs, paid), a.repeat)
        steps = {s["id"]: s.get("outcome") for s in rep["steps"]}
        record(label, secs, {"licence_state": rep["outputs"]["licence-state"], "exit": rep["exit_code"],
                             "repo_count": rep["outputs"].get("repo-count"),
                             "finding_count": rep["outputs"].get("finding-count"),
                             "escalation_count": rep["outputs"].get("escalation-count"), "steps": steps})

    # ---------------------------------------------------------------------------------------------- entry per Python
    for label, ws, inputs in (("org-100", org_root, org_in), ("scan-big-5000", big5, {}),
                              ("scan-big-20000", big20, {}), ("diff-big-5000", pair, diff_in)):
        files = {}
        for v, p in present.items():
            secs, last = timed(entry(p, ws, inputs), a.repeat)
            record("%s entry python%s" % (label, v), secs, {"rc": last["rc"], "summary_bytes": last["summary_bytes"],
                                                            "out_files": len(last["files"])})
            files[v] = last["files"]
        res["u9"][label] = {"versions": sorted(files), "identical": len({json.dumps(x) for x in files.values()}) == 1,
                            "sha256_prefix": {k: x[:16] for k, x in next(iter(files.values())).items()}
                            if len(files) and len(next(iter(files.values()))) <= 12 else
                            {"files": len(next(iter(files.values())))}}

    # ---------------------------------------------------------------------------------------------- CLI alone
    if cli_dir:
        org_cases = [(os.path.join(org_root, n), n) for n in names]
        for label, cases in (("org-100", org_cases), ("scan-big-5000", [(big5, NAME)]),
                             ("scan-big-20000", [(big20, NAME)]),
                             ("diff-big-5000", [(os.path.join(pair, "base"), NAME),
                                                (os.path.join(pair, "head"), NAME)])):
            outs = {}
            for v, p in present.items():
                secs, last = timed(cli_all(p, cases), a.repeat)
                record("%s CLI alone python%s" % (label, v), secs, {"trees": len(cases)})
                outs[v] = last
            res["u9"][label + " CLI"] = {"versions": sorted(outs), "identical": len({tuple(x) for x in outs.values()})
                                         == 1, "trees": len(cases)}
    else:
        res["runs"]["CLI alone"] = "not measured (export/ is absent)"

    H.cleanup()
    B1.tearDownModule()
    shutil.rmtree(os.path.dirname(plain), ignore_errors=True)
    if not a.keep:
        shutil.rmtree(root, ignore_errors=True)
    res["corpora"]["org-100"].pop("names")
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, sort_keys=True, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    main()
