"""Check vendor/ against vendor/MANIFEST.json (R-2): every listed file present with the listed git blob SHA-1 and
sha256, and no file that the manifest does not list (Python's own __pycache__ directories aside)."""
import hashlib
import json
import os

MANIFEST = "MANIFEST.json"
SCHEMA = "repogrant-action.vendor-manifest/v1"


def blob_sha1(data):
    """git's object id for a blob with these bytes (what `git hash-object` prints)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load(vendor_dir):
    with open(os.path.join(vendor_dir, MANIFEST), encoding="utf-8") as fh:
        return json.load(fh)


def check(vendor_dir):
    """Returns a list of problems (empty = vendor/ is exactly what the manifest lists)."""
    try:
        m = load(vendor_dir)
    except (OSError, ValueError) as e:
        return ["manifest unreadable (%s)" % type(e).__name__]
    if not isinstance(m, dict) or m.get("schema") != SCHEMA or not isinstance(m.get("files"), list):
        return ["manifest is not %s" % SCHEMA]
    problems, listed = [], set()
    for f in m["files"]:
        rel = f.get("path") if isinstance(f, dict) else None
        if not isinstance(rel, str) or rel in listed or rel == MANIFEST or rel.startswith("/") or ".." in rel.split("/"):
            problems.append("manifest entry is malformed: %r" % (rel,))
            continue
        listed.add(rel)
        p = os.path.join(vendor_dir, *rel.split("/"))
        if os.path.islink(p) or not os.path.isfile(p):
            problems.append("missing: %s" % rel)
            continue
        with open(p, "rb") as fh:
            data = fh.read()
        if blob_sha1(data) != f.get("git_blob_sha1"):
            problems.append("git blob differs: %s" % rel)
        elif hashlib.sha256(data).hexdigest() != f.get("sha256") or len(data) != f.get("bytes"):
            problems.append("sha256 or size differs: %s" % rel)
    for d, dirs, names in os.walk(vendor_dir):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for name in names:
            rel = os.path.relpath(os.path.join(d, name), vendor_dir).replace(os.sep, "/")
            if rel != MANIFEST and rel not in listed:
                problems.append("not in manifest: %s" % rel)
    return problems
