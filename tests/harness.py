"""Runs the wrapper's tiered steps the way builds 1 and 2 ran them (init -> select -> detect -> render -> cleanup),
calling the entry directly with the tier as its explicit argument ("direct entry"). Test tool only.

Build 3: action.yml also has the licence steps and the actions/setup-python and actions/cache steps; the whole
action.yml is run by tests/run_local.py. This harness skips the licence steps, so no licence.json exists and the
tier is the one given here (the entry's check against licence.json does not apply). `licence_key_given=True` puts a
dummy key into RG_LICENCE_KEY for every step run here, to show that none of them reads it (only licence-prep and
licence do).

Not simulated: GitHub's expression evaluation (the RG_* variables are set here the way action.yml maps the inputs),
the runner itself (BUSINESS-PHASE2-1.md §6).
"""
import os
import re
import shutil
import subprocess
import tempfile

ACTION = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DUMMY_KEY = "rg-harness-dummy-key-not-read-by-these-steps"
CMD = re.compile(r"^::(warning|error|notice)(?: ([^:]*))?::(.*)$")
INPUT_ENV = {"mode": "RG_MODE", "path": "RG_PATH", "base-path": "RG_BASE_PATH", "head-path": "RG_HEAD_PATH",
             "repos": "RG_REPOS", "repos-file": "RG_REPOS_FILE", "max-repos": "RG_MAX_REPOS",
             "fail-on": "RG_FAIL_ON", "fail-on-severity": "RG_FAIL_ON_SEVERITY",
             "fail-on-judgeability-loss": "RG_FAIL_ON_JUDGEABILITY_LOSS", "out-dir": "RG_OUT_DIR",
             "on-licence-loss": "RG_ON_LICENCE_LOSS", "on-error": "RG_ON_ERROR", "keep-reports": "RG_KEEP_REPORTS"}


def unesc(s):
    return s.replace("%0D", "\r").replace("%0A", "\n").replace("%3A", ":").replace("%2C", ",").replace("%25", "%")


def parse_commands(stdout):
    anns = []
    for line in stdout.splitlines():
        m = CMD.match(line)
        if m:
            props = {}
            for kv in (m.group(2) or "").split(","):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    props[k] = unesc(v)
            anns.append({"level": m.group(1), "props": props, "message": unesc(m.group(3))})
    return anns


def read_outputs(path):
    out = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    out[k] = v
    return out


def run(python, workspace, tier, name, inputs=None, licence_key_given=False, runner_temp=None, action_dir=ACTION,
        stop_after=None, extra_env=None, after_step=None):
    """after_step(step name, work directory): called after each step (build 4: to remove a tree between select and
    detect, so that one detector run fails)."""
    inputs = inputs or {}
    rt = runner_temp or tempfile.mkdtemp(prefix="rg-runner-temp-")
    work = tempfile.mkdtemp(prefix="repogrant.", dir=rt)  # action.yml: mktemp -d "$RUNNER_TEMP/repogrant.XXXXXXXX"
    base_env = {k: v for k, v in os.environ.items() if not k.startswith(("RG_", "GITHUB_", "RUNNER_"))}
    base_env.update({"GITHUB_WORKSPACE": workspace, "RUNNER_TEMP": rt})
    steps = [("init", []), ("select", ["--tier", tier]), ("detect", []), ("render", ["--tier", tier]),
             ("cleanup", [])]
    res = {"steps": {}, "annotations": [], "summary": "", "outputs": {}, "work": work, "runner_temp": rt}
    for step, extra in steps:
        if stop_after and step == "cleanup" and stop_after != "cleanup":
            break
        env = dict(base_env)
        env.update(extra_env or {})
        env.update({"RG_PY": python, "RG_ACTION_PATH": action_dir, "RG_WORK": work})
        if licence_key_given:
            env["RG_LICENCE_KEY"] = DUMMY_KEY
        if step == "select":
            env["RG_NAME"] = name
            for k, v in INPUT_ENV.items():
                env[v] = inputs.get(k, "")
        if step == "render":
            env["RG_NAME"] = name
        d = tempfile.mkdtemp(prefix="rg-step-")
        env["GITHUB_OUTPUT"] = os.path.join(d, "output")
        env["GITHUB_STEP_SUMMARY"] = os.path.join(d, "summary")
        if step == "cleanup":
            res["work_snapshot"] = sorted(os.listdir(work)) if os.path.isdir(work) else None
        p = subprocess.run([python, "-E", "-s", "-X", "utf8", "-m", "wrapper", step, "--work", work] + extra, cwd=action_dir,
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out = p.stdout.decode("utf-8")
        res["steps"][step] = {"rc": p.returncode, "stdout": out, "stderr": p.stderr.decode("utf-8", "replace")}
        res["annotations"] += parse_commands(out)
        if os.path.isfile(env["GITHUB_STEP_SUMMARY"]):
            with open(env["GITHUB_STEP_SUMMARY"], encoding="utf-8") as fh:
                res["summary"] += fh.read()
        res["outputs"].update(read_outputs(env["GITHUB_OUTPUT"]))
        shutil.rmtree(d)
        if after_step:
            after_step(step, work)
        if step == stop_after:
            break
    res["work_exists_after"] = os.path.exists(work)
    return res


def cli(python, cli_dir, tree, name):
    """The published CLI's form: `python3 -m repogrant check <tree> --name <name>`, from a directory holding the
    `repogrant` package. Returns (rc, stdout bytes)."""
    p = subprocess.run([python, "-m", "repogrant", "check", tree, "--name", name], cwd=cli_dir,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout
