"""Run action.yml locally, the way the GitHub runner runs a composite action (a minimal re-implementation; neither
`act` nor Docker is used). Test tool only. Adapted from FlagParity's tests/run_local.py (commit 5a4903f): RepoGrant
bundles no YAML parser (R-1: standard library only), so action.yml is read with the small parser below, which takes
only the subset action.yml uses; test_build3 compares its result with PyYAML's when a Python with PyYAML is present.

What is simulated:
  * `uses: actions/setup-python@<sha>`: not executed; its `python-path` output is the given python (the requested
    `python-version` is compared with that python's version and a mismatch is reported in `notes`).
  * `uses: actions/cache/restore@<sha>` and `actions/cache/save@<sha>`: a local store directory stands in for the
    GitHub cache service (one sub-directory per cache key: `meta.json` and `data/`). Only what the pinned version
    documents is modelled (as in FlagParity): restore of the exact `key` (`cache-hit` = 'true'), else of the most
    recently created entry whose key starts with a `restore-keys` line (`cache-hit` = 'false'); entries are
    immutable (saving an existing key is a warning, not a failure). Not modelled: branch scopes, versions,
    compression, eviction, size limits.
  * `run` steps: written to a file and run with `bash --noprofile --norc -eo pipefail FILE` (GitHub's
    `shell: bash`), with GITHUB_WORKSPACE, GITHUB_ACTION_PATH, GITHUB_OUTPUT (per step), GITHUB_STEP_SUMMARY (per
    step), RUNNER_TEMP and the step's `env`.
  * Expressions: `inputs.<name>`, `github.action_path`, `github.repository`, `github.event_name`,
    `github.event.<path>` (missing -> ''), `steps.<id>.outputs.<name>`, `always()`, and in `if:` `&&` of those,
    `success()` and `<expr> == '<literal>'` / `!=`.
  * After a failed step, later steps run only when their `if:` contains `always()` (GitHub's implicit success()).
  * The work directory and the licence cache directory are copied just before the `cleanup` step
    (`work_snapshot`, `cache_dir_snapshot`), so that tests can read what cleanup removes.
Workflow commands (::warning/::error/::notice) on stdout are parsed into annotations.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ACTION = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPR = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
CMP = re.compile(r"^(\S+)\s*(==|!=)\s*'([^']*)'$")
CMD = re.compile(r"^::(warning|error|notice)(?: ([^:]*))?::(.*)$")
TEMP_DIRS = []  # every temporary directory run() creates; the tests remove them


# ------------------------------------------------------------------------------------------ a small YAML subset
class YamlSubsetError(ValueError):
    pass


def _strip_comment(text):
    """Removes a ` # comment` from a plain scalar (a '#' preceded by whitespace)."""
    m = re.search(r"\s#", text)
    return text[:m.start()].rstrip() if m else text.rstrip()


def _scalar(text):
    t = text.strip()
    if t.startswith("'"):
        out, i = [], 1
        while i < len(t):
            if t[i] == "'":
                if i + 1 < len(t) and t[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                rest = t[i + 1:].strip()
                if rest and not rest.startswith("#"):
                    raise YamlSubsetError("text after a quoted scalar: %r" % text)
                return "".join(out)
            out.append(t[i])
            i += 1
        raise YamlSubsetError("unterminated quoted scalar: %r" % text)
    if t.startswith('"'):
        raise YamlSubsetError("double-quoted scalars are not in the subset: %r" % text)
    return _strip_comment(t)


def load_yaml_subset(text):
    """Block mappings, block sequences of mappings (`- key: value`), plain and single-quoted scalars, `|` literal
    blocks and full-line comments. Every scalar is a string. Anything else raises YamlSubsetError."""
    lines = [ln.rstrip("\n") for ln in text.split("\n")]
    pos = [0]

    def indent(ln):
        return len(ln) - len(ln.lstrip(" "))

    def skip_blank():
        while pos[0] < len(lines) and (not lines[pos[0]].strip() or lines[pos[0]].lstrip().startswith("#")):
            pos[0] += 1

    def block_scalar(min_indent):
        buf, ind = [], None
        while pos[0] < len(lines):
            ln = lines[pos[0]]
            if ln.strip() and indent(ln) < min_indent:
                break
            if ln.strip():
                ind = indent(ln) if ind is None else ind
                buf.append(ln[ind:])
            else:
                buf.append("")
            pos[0] += 1
        while buf and buf[-1] == "":
            buf.pop()
        return "\n".join(buf) + "\n"

    def mapping(ind, first=None):
        out = {}
        while True:
            if first is not None:
                body, first = first, None
            else:
                skip_blank()
                if pos[0] >= len(lines) or indent(lines[pos[0]]) != ind or lines[pos[0]].lstrip().startswith("- "):
                    return out
                body = lines[pos[0]].strip()
                pos[0] += 1
            m = re.match(r"^([A-Za-z0-9_.-]+):(?:\s+(.*))?$", body)
            if not m:
                raise YamlSubsetError("not a mapping entry: %r" % body)
            k, v = m.group(1), m.group(2)
            if k in out:
                raise YamlSubsetError("duplicate key %r" % k)
            if v is None or v.strip() == "" or v.strip().startswith("#"):
                skip_blank()
                nxt = lines[pos[0]] if pos[0] < len(lines) else ""
                if nxt.strip() and indent(nxt) > ind:
                    out[k] = sequence(indent(nxt)) if nxt.lstrip().startswith("- ") else mapping(indent(nxt))
                elif nxt.strip() and indent(nxt) == ind and nxt.lstrip().startswith("- "):
                    out[k] = sequence(ind)
                else:
                    out[k] = ""
            elif v.strip() == "|":
                out[k] = block_scalar(ind + 1)
            else:
                out[k] = _scalar(v)

    def sequence(ind):
        out = []
        while True:
            skip_blank()
            if pos[0] >= len(lines) or indent(lines[pos[0]]) != ind or not lines[pos[0]].lstrip().startswith("- "):
                return out
            item = lines[pos[0]].strip()[2:].strip()
            pos[0] += 1
            out.append(mapping(ind + 2, first=item))

    skip_blank()
    doc = mapping(0)
    skip_blank()
    if pos[0] < len(lines):
        raise YamlSubsetError("unparsed line %d: %r" % (pos[0] + 1, lines[pos[0]]))
    return doc


def load_action(action_dir):
    with open(os.path.join(action_dir, "action.yml"), encoding="utf-8") as fh:
        return load_yaml_subset(fh.read())


# ------------------------------------------------------------------------------------------ expressions
def _event_path(event, path):
    cur = event
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return ""
        cur = cur[part]
    return "" if cur is None else cur


def evaluate(expr, ctx):
    if expr == "always()":
        return True
    m = re.fullmatch(r"inputs\.([A-Za-z0-9_-]+)", expr)
    if m:
        return ctx["inputs"][m.group(1)]
    if expr == "github.action_path":
        return ctx["action_dir"]
    if expr in ("github.repository", "github.event_name"):
        return ctx["github"].get(expr.split(".", 1)[1], "")
    m = re.fullmatch(r"github\.event\.([A-Za-z0-9_.]+)", expr)
    if m:
        return _event_path(ctx["github"].get("event") or {}, m.group(1))
    m = re.fullmatch(r"steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)", expr)
    if m:
        return ctx["steps"].get(m.group(1), {}).get("outputs", {}).get(m.group(2), "")
    raise ValueError("expression not supported by run_local: %r" % expr)


def substitute(text, ctx):
    return EXPR.sub(lambda m: str(evaluate(m.group(1), ctx)), str(text))


def condition(cond, ctx):
    m = EXPR.fullmatch(cond)
    body = m.group(1) if m else cond
    ok, status = True, False
    for term in [t.strip() for t in body.split("&&")]:
        if term == "always()":
            status = True
        elif term == "success()":
            ok = ok and not ctx["failed"]
        else:
            c = CMP.match(term)
            if not c:
                raise ValueError("if: %r not supported by run_local" % cond)
            v = str(evaluate(c.group(1), ctx))
            ok = ok and ((v == c.group(3)) if c.group(2) == "==" else (v != c.group(3)))
    if not status and ctx["failed"]:
        ok = False
    return ok


# ------------------------------------------------------------------------------------------ cache store
def _entries(store):
    out = []
    for name in os.listdir(store) if os.path.isdir(store) else []:
        meta = os.path.join(store, name, "meta.json")
        if os.path.isfile(meta):
            with open(meta, encoding="utf-8") as fh:
                out.append(json.load(fh))
    return out


def seed_cache(store, key, files, created_ns):
    """Put an entry into the store the way a previous run's save would have (test material)."""
    d = os.path.join(store, key)
    os.makedirs(os.path.join(d, "data"))
    for rel, data in files.items():
        with open(os.path.join(d, "data", rel), "wb") as fh:
            fh.write(data)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump({"key": key, "created_ns": created_ns}, fh)


def cache_restore(store, path, key, restore_keys):
    matched = None
    if os.path.isfile(os.path.join(store, key, "meta.json")):
        matched = key
    else:
        for prefix in [x.strip() for x in restore_keys.splitlines() if x.strip()]:
            cands = [e for e in _entries(store) if e["key"].startswith(prefix)]
            if cands:
                matched = max(cands, key=lambda e: e["created_ns"])["key"]
                break
    if matched:
        os.makedirs(path, exist_ok=True)
        src = os.path.join(store, matched, "data")
        for name in os.listdir(src):
            shutil.copy2(os.path.join(src, name), os.path.join(path, name))
    return {"cache-hit": "true" if matched == key else "false", "cache-primary-key": key,
            "cache-matched-key": matched or ""}


def cache_save(store, path, key):
    """Returns (saved, warning | None). Like the real save (as FlagParity models it), never fails the step."""
    if os.path.isfile(os.path.join(store, key, "meta.json")):
        return False, "Failed to save: cache entry %s already exists (run_local)" % key
    if not os.path.isdir(path) or not os.listdir(path):
        return False, "Path Validation Error: nothing to save at %s (run_local)" % path
    os.makedirs(store, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".saving-", dir=store)
    shutil.copytree(path, os.path.join(tmp, "data"))
    with open(os.path.join(tmp, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump({"key": key, "created_ns": time.time_ns()}, fh)
    try:
        os.rename(tmp, os.path.join(store, key))
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        return False, "Failed to save: another job created cache entry %s first (run_local)" % key
    return True, None


def read_outputs(path):
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh.read().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
    return out


def _unesc(s):
    return s.replace("%0D", "\r").replace("%0A", "\n").replace("%3A", ":").replace("%2C", ",").replace("%25", "%")


# ------------------------------------------------------------------------------------------ the run
def run(workspace, python, inputs=None, runner_temp=None, stop_after=None, extra_env=None, action_dir=None,
        licence_key=None, cache_store=None, github=None):
    """github: {"repository", "event_name", "event"} (default: acme/demo, push, {})."""
    action_dir = action_dir or ACTION
    if licence_key and licence_key.strip() and os.path.realpath(action_dir) == os.path.realpath(ACTION):
        # T-11: the shipped wrapper/licence_config.py holds RepoGrant's real Polar identifiers and the production
        # endpoint, so the shipped Action with a key would ask the real Polar. Tests use a copy (licence_harness).
        raise ValueError("refusing to run the shipped action/ with a licence key (it would call the real Polar); "
                         "use a copy from tests/licence_harness.py")
    meta = load_action(action_dir)
    declared = meta.get("inputs", {})
    given = dict(inputs or {})
    if licence_key is not None:
        given["licence-key"] = licence_key
    unknown = sorted(set(given) - set(declared))
    if unknown:
        raise ValueError("unknown input(s): %s" % ", ".join(unknown))
    gh_ctx = {"repository": "acme/demo", "event_name": "push", "event": {}}
    gh_ctx.update(github or {})
    ctx = {"inputs": {k: str(given.get(k, v.get("default", ""))) for k, v in declared.items()}, "steps": {},
           "action_dir": action_dir, "failed": False, "github": gh_ctx}
    if not runner_temp:
        runner_temp = tempfile.mkdtemp(prefix="rg-runner-temp-")
        TEMP_DIRS.append(runner_temp)
    if cache_store is None:
        cache_store = tempfile.mkdtemp(prefix="rg-cache-store-")
        TEMP_DIRS.append(cache_store)
    steps_dir = tempfile.mkdtemp(prefix="rg-steps-")
    snapshot_root = tempfile.mkdtemp(prefix="rg-snapshot-")
    TEMP_DIRS.append(snapshot_root)
    base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
    base.update(GITHUB_WORKSPACE=os.path.abspath(workspace), GITHUB_ACTION_PATH=action_dir, RUNNER_TEMP=runner_temp,
                GITHUB_ACTIONS="true", CI="true")
    base.update(extra_env or {})
    report = {"steps": [], "annotations": [], "summary": "", "stdout": "", "notes": [], "runner_temp": runner_temp,
              "cache_store": cache_store, "cache_events": [], "action_dir": action_dir}
    failed = None
    for n, step in enumerate(meta["runs"]["steps"]):
        sid = step.get("id", "step%d" % n)
        go = condition(str(step["if"]).strip(), ctx) if "if" in step else not ctx["failed"]
        if not go:
            report["steps"].append({"id": sid, "outcome": "skipped"})
            ctx["steps"][sid] = {"outputs": {}}
            continue
        if sid == "cleanup":
            work = ctx["steps"].get("init", {}).get("outputs", {}).get("work")
            if work and os.path.isdir(work):
                shutil.copytree(work, os.path.join(snapshot_root, "work"))
                report["work_snapshot"] = os.path.join(snapshot_root, "work")
            cpath = ctx["steps"].get("licence-prep", {}).get("outputs", {}).get("cache-path")
            if cpath and os.path.isdir(cpath):
                shutil.copytree(cpath, os.path.join(snapshot_root, "cache-dir"))
                report["cache_dir_snapshot"] = os.path.join(snapshot_root, "cache-dir")
        if "uses" in step:
            uses = step["uses"]
            w = {k: substitute(v, ctx) for k, v in (step.get("with") or {}).items()}
            if uses.startswith("actions/cache/restore@"):
                outs = cache_restore(cache_store, w["path"], w["key"], w.get("restore-keys", ""))
                ctx["steps"][sid] = {"outputs": outs}
                report["cache_events"].append({"op": "restore", "key": w["key"], "matched": outs["cache-matched-key"],
                                               "hit": outs["cache-hit"]})
                report["steps"].append({"id": sid, "outcome": "simulated", "uses": uses})
                continue
            if uses.startswith("actions/cache/save@"):
                saved, warn = cache_save(cache_store, w["path"], w["key"])
                if warn:
                    report["annotations"].append({"level": "warning", "message": warn})
                ctx["steps"][sid] = {"outputs": {}}
                report["cache_events"].append({"op": "save", "key": w["key"], "saved": saved})
                report["steps"].append({"id": sid, "outcome": "simulated", "uses": uses})
                continue
            if not uses.startswith("actions/setup-python@"):
                raise ValueError("uses: %s not supported by run_local" % uses)
            want = str((step.get("with") or {}).get("python-version", ""))
            have = subprocess.run([python, "-c", "import sys;print('%d.%d.%d' % sys.version_info[:3])"],
                                  capture_output=True, text=True, check=True).stdout.strip()
            if want and not (have == want or have.startswith(want + ".")):
                report["notes"].append("setup-python asks for %s; local python is %s" % (want, have))
            ctx["steps"][sid] = {"outputs": {"python-path": python, "python-version": have}}
            report["steps"].append({"id": sid, "outcome": "simulated", "uses": uses, "python": have})
            continue
        if step.get("shell") != "bash":
            raise ValueError("step %s: only shell: bash is supported" % sid)
        out_f = os.path.join(steps_dir, "%s.output" % sid)
        sum_f = os.path.join(steps_dir, "%s.summary" % sid)
        scr_f = os.path.join(steps_dir, "%s.sh" % sid)
        open(out_f, "w").close()
        open(sum_f, "w").close()
        with open(scr_f, "w", encoding="utf-8") as fh:
            fh.write(substitute(step["run"], ctx))
        env = dict(base)
        env.update({k: substitute(v, ctx) for k, v in (step.get("env") or {}).items()})
        env.update(GITHUB_OUTPUT=out_f, GITHUB_STEP_SUMMARY=sum_f)
        p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", scr_f], env=env,
                           cwd=os.path.abspath(workspace), capture_output=True, text=True)
        for line in p.stdout.splitlines():
            m = CMD.match(line)
            if m:
                props = {}
                for kv in (m.group(2) or "").split(","):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        props[k] = _unesc(v)
                report["annotations"].append({"level": m.group(1), "message": _unesc(m.group(3)), "props": props})
            else:
                report["stdout"] += line + "\n"
        with open(sum_f, encoding="utf-8") as fh:
            report["summary"] += fh.read()
        ctx["steps"][sid] = {"outputs": read_outputs(out_f)}
        report["steps"].append({"id": sid, "outcome": "success" if p.returncode == 0 else "failure",
                                "exit_code": p.returncode, "stderr": p.stderr[-2000:]})
        if p.returncode != 0 and failed is None:
            failed = p.returncode
            ctx["failed"] = True
        if stop_after and sid == stop_after:
            report["stopped_after"] = sid
            break
    report["work"] = ctx["steps"].get("init", {}).get("outputs", {}).get("work")
    report.setdefault("work_snapshot", report["work"])
    report["step_outputs"] = {k: v["outputs"] for k, v in ctx["steps"].items()}
    report["outputs"] = {k: substitute(v.get("value", ""), ctx) for k, v in (meta.get("outputs") or {}).items()}
    report["exit_code"] = failed or 0
    shutil.rmtree(steps_dir, ignore_errors=True)
    return report


if __name__ == "__main__":
    def opt(name, default=None):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    rep = run(opt("--workspace"), opt("--python", sys.executable), json.loads(opt("--inputs", "{}")))
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    sys.exit(rep["exit_code"])
