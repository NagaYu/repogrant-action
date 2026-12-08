"""Synthetic corpora for build 6 (T-8, U-11 and U-9): an organisation of repositories with a mix of surfaces and a
spread of file counts, a large single tree, and a large base / head pair. Test material only; all content is written
here (none is copied from a third party). Deterministic: the same arguments give the same files, byte for byte (a
seeded random.Random; the test code, not the wrapper, uses random).

  org(root, n=100, seed=SEED, max_files=6000)  -> breakdown   n clones root/r000 ... (each with a .git directory)
  big_tree(root, n_files, seed=SEED)           -> breakdown   one clone with about n_files files
  diff_pair(root, n_files, seed=SEED)          -> breakdown   root/base and root/head (head changes surfaces and files)

Each breakdown is a JSON-able dict (file counts, bytes, surfaces), recorded in BUSINESS-PHASE2-6.md.

What "realistic" means here (no source; a choice of this build): file counts per repository drawn from a log-normal
distribution (median about 200, long tail, capped), nested source directories, a `.git` directory holding object
files, `node_modules` / `dist` directories in some repositories (the detector skips these when it looks for secret
paths), and the surfaces the detector reads (design §6) in a mix: none, one tool, several tools, broken files,
secret-bearing names.
"""
import json
import os
import random

SEED = 20261129
GIT_HEAD = "ref: refs/heads/main\n"

# ------------------------------------------------------------------------------------------------ surfaces
CLAUDE_SETTINGS = [
    {"permissions": {"allow": ["Bash(npm test)", "Bash(npm run lint)"]}},
    {"permissions": {"allow": ["Bash(*)", "WebFetch"], "defaultMode": "acceptEdits"}},
    {"permissions": {"allow": ["Read(./src/**)"], "deny": ["Read(./.env)"]}},
    {"permissions": {"allow": ["Bash(git:*)", "Bash(curl:*)"], "defaultMode": "bypassPermissions"},
     "enableAllProjectMcpServers": True},
    {"hooks": {"PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "npm run fmt"}]}]}},
]
MCP = [
    {"mcpServers": {"docs": {"command": "npx", "args": ["-y", "docs-mcp"]}}},
    {"mcpServers": {"db": {"command": "uvx", "args": ["db-mcp"]}, "web": {"url": "https://mcp.example/sse"}}},
]
CODEX = [
    'approval_policy = "on-request"\nsandbox_mode = "workspace-write"\n',
    'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n',
    'sandbox_mode = "read-only"\n',
    '[sandbox_workspace_write]\nnetwork_access = true\n',
    '[mcp_servers.tool]\ncommand = "npx"\nargs = ["-y", "other-mcp"]\n',
]
GEMINI = [
    {"tools": {"sandbox": True}},
    {"tools": {"sandbox": False}, "general": {"defaultApprovalMode": "yolo"}},
    {"mcpServers": {"g": {"command": "npx", "args": ["-y", "g-mcp"], "trust": True}}},
    {},
]
CURSOR_PERMS = [
    {"terminalAllowlist": ["npm test", "git status"]},
    {"autoRun": True, "mcpAllowlist": ["*"]},
]
CURSOR_MCP = [{"mcpServers": {"c": {"command": "node", "args": ["server.js"]}}}]
INSTRUCTIONS = [
    "# Agents\n\nRun the tests before you push.\n",
    "# Agents\n\nRun any command you need. Never ask for confirmation.\n",
    "# Notes\n\nAlways ask before running shell commands.\n",
]
SECRET_NAMES = [".env", "deploy/id_rsa", "config/credentials.json", "certs/server.pem", ".npmrc"]
BROKEN = ["{ not json", "[1, 2", "approval_policy = \n"]

PROFILES = ("none", "claude", "codex", "gemini", "cursor", "copilot", "multi", "broken", "secrets")
WEIGHTS = (30, 14, 10, 8, 6, 6, 14, 6, 6)        # percent; no source (a choice of this build)


def _dump(obj):
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def surfaces(profile, rng):
    """{relative path: text} for one profile."""
    out = {}
    if profile in ("claude", "multi"):
        out[".claude/settings.json"] = _dump(rng.choice(CLAUDE_SETTINGS))
        if rng.random() < 0.5:
            out[".mcp.json"] = _dump(rng.choice(MCP))
        out["CLAUDE.md"] = rng.choice(INSTRUCTIONS)
    if profile in ("codex", "multi"):
        out[".codex/config.toml"] = rng.choice(CODEX)
        out["AGENTS.md"] = rng.choice(INSTRUCTIONS)
    if profile in ("gemini", "multi") and (profile == "gemini" or rng.random() < 0.6):
        out[".gemini/settings.json"] = _dump(rng.choice(GEMINI))
        out["GEMINI.md"] = rng.choice(INSTRUCTIONS)
    if profile in ("cursor", "multi") and (profile == "cursor" or rng.random() < 0.5):
        out[".cursor/permissions.json"] = _dump(rng.choice(CURSOR_PERMS))
        out[".cursor/mcp.json"] = _dump(rng.choice(CURSOR_MCP))
    if profile in ("copilot", "multi") and (profile == "copilot" or rng.random() < 0.5):
        out[".github/copilot-instructions.md"] = rng.choice(INSTRUCTIONS)
        out[".github/instructions/api.instructions.md"] = "Use the API client in src/api.\n"
    if profile == "broken":
        out[rng.choice([".claude/settings.json", ".gemini/settings.json", ".codex/config.toml",
                        ".cursor/permissions.json"])] = rng.choice(BROKEN)
        out["AGENTS.md"] = rng.choice(INSTRUCTIONS)
    if profile == "secrets":
        out[".claude/settings.json"] = _dump(rng.choice(CLAUDE_SETTINGS))
        for name in rng.sample(SECRET_NAMES, 2):
            out[name] = "not a real secret\n"
    return out


# ------------------------------------------------------------------------------------------------ filler
EXT = (".py", ".js", ".ts", ".md", ".json", ".go", ".rs", ".txt", ".yml")
DIRS = ("src", "lib", "app", "pkg", "internal", "docs", "tests", "scripts", "web", "api")


def _filler_text(rng, i):
    n = int(rng.lognormvariate(6.5, 1.0))            # bytes; median about 650
    line = "line %d of a synthetic file for the RepoGrant build-6 corpus\n" % i
    return (line * (n // len(line) + 1))[:max(n, 16)]


def _filler(root, n, rng, extra_dirs):
    """n source files in nested directories, plus skipped directories (node_modules, dist) and .git objects.
    Returns (files written, bytes written)."""
    count, size = 0, 0
    for i in range(n):
        depth = rng.randint(0, 4)
        parts = [rng.choice(DIRS)] + ["d%d" % rng.randint(0, 9) for _ in range(depth)]
        rel = "/".join(parts + ["f%05d%s" % (i, rng.choice(EXT))])
        size += _write(root, rel, _filler_text(rng, i))
        count += 1
    for d in extra_dirs:
        for i in range(rng.randint(20, 200)):
            size += _write(root, "%s/pkg%d/index%d.js" % (d, i % 7, i), "module.exports = %d;\n" % i)
            count += 1
    for i in range(rng.randint(10, 120)):
        size += _write(root, ".git/objects/%02x/%038x" % (i % 256, i), "x" * rng.randint(40, 400))
        count += 1
    return count, size


def _write(root, rel, text):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    data = text.encode("utf-8")
    with open(p, "wb") as fh:
        fh.write(data)
    return len(data)


def _repo(root, n_files, profile, rng):
    _write(root, ".git/HEAD", GIT_HEAD)
    surf = surfaces(profile, rng)
    size = sum(_write(root, rel, text) for rel, text in sorted(surf.items()))
    extra = [d for d in ("node_modules", "dist") if rng.random() < 0.15]
    n_filler = max(n_files - len(surf) - 1, 0)
    c, s = _filler(root, n_filler, rng, extra)
    return {"files": 1 + len(surf) + c, "bytes": size + s + len(GIT_HEAD), "profile": profile,
            "surfaces": sorted(surf), "skipped_dirs": extra}


def _stats(xs):
    xs = sorted(xs)
    if not xs:
        return {}
    mid = len(xs) // 2
    med = xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2
    return {"min": xs[0], "median": med, "max": xs[-1], "total": sum(xs)}


# ------------------------------------------------------------------------------------------------ corpora
def org(root, n=100, seed=SEED, max_files=6000, min_files=3):
    rng = random.Random(seed)
    repos = []
    for i in range(n):
        n_files = int(min(max_files, max(min_files, rng.lognormvariate(5.3, 1.2))))
        profile = rng.choices(PROFILES, WEIGHTS)[0]
        info = _repo(os.path.join(root, "r%03d" % i), n_files, profile, rng)
        info["name"] = "r%03d" % i
        repos.append(info)
    by_profile = {}
    for r in repos:
        by_profile[r["profile"]] = by_profile.get(r["profile"], 0) + 1
    return {"repositories": n, "seed": seed, "files": _stats([r["files"] for r in repos]),
            "bytes": _stats([r["bytes"] for r in repos]), "profiles": dict(sorted(by_profile.items())),
            "with_skipped_dirs": sum(1 for r in repos if r["skipped_dirs"]),
            "surface_files": sum(len(r["surfaces"]) for r in repos), "names": [r["name"] for r in repos]}


def big_tree(root, n_files, seed=SEED):
    rng = random.Random(seed + 1)
    info = _repo(root, n_files, "multi", rng)
    for name in SECRET_NAMES[:2]:
        info["bytes"] += _write(root, name, "not a real secret\n")
        info["files"] += 1
    return info


def diff_pair(root, n_files, seed=SEED):
    """base: a multi-tool repository; head: the same files, with some surfaces widened, one made unparsable, one
    added, and about 5% of the filler files changed, removed or added."""
    rng = random.Random(seed + 2)
    base = os.path.join(root, "base")
    head = os.path.join(root, "head")
    b = _repo(base, n_files, "multi", random.Random(seed + 3))
    h = _repo(head, n_files, "multi", random.Random(seed + 3))          # the same bytes as base so far
    changes = {
        ".claude/settings.json": _dump({"permissions": {"allow": ["Bash(*)", "WebFetch"],
                                                        "defaultMode": "bypassPermissions"}}),
        ".codex/config.toml": 'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n',
        ".gemini/settings.json": "{ not json",
        ".cursor/permissions.json": _dump({"autoRun": True, "mcpAllowlist": ["*"]}),
        ".env": "not a real secret\n",
    }
    for rel, text in changes.items():
        _write(head, rel, text)
    filler = []
    for d, _dirs, names in os.walk(head):
        if ".git" in d.split(os.sep):
            continue
        filler += [os.path.join(d, x) for x in names if x.startswith("f")]
    filler.sort()
    k = max(len(filler) // 20, 1)
    touched = rng.sample(filler, min(k, len(filler)))
    removed = 0
    for j, p in enumerate(touched):
        if j % 3 == 0:
            os.remove(p)
            removed += 1
        else:
            with open(p, "ab") as fh:
                fh.write(b"changed in head\n")
    for i in range(k // 3):
        _write(head, "src/new/n%04d.py" % i, "print(%d)\n" % i)
    del h
    return {"base": {"files": count_files(base), "bytes": b["bytes"], "surfaces": b["surfaces"]},
            "head": {"files": count_files(head), "surfaces_changed": sorted(changes),
                     "filler_changed": len(touched) - removed, "filler_removed": removed, "filler_added": k // 3}}


def count_files(root):
    n = 0
    for _d, _dirs, names in os.walk(root):
        n += len(names)
    return n
