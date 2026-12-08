"""Build action/vendor/ from the public repository (BUSINESS-PHASE1-DESIGN.md §1.2, R-2). Development tool: it is
never run by the Action.

  python3 -I action/tools/build_vendor.py --src <git checkout of NagaYu/repogrant> [--commit <40-hex sha>]

What it does (and refuses to do):
  1. Reads the files from the git object database of --src at --commit (default: the pinned COMMIT below), not
     from its working tree, so local edits in the checkout cannot leak in.
  2. Checks, before copying anything, that the commit's tree for repogrant/repogrant/ is TREE (16 files), and that
     LICENSE and SEMANTICS.md have the blob SHAs recorded in the design. Any mismatch -> abort, vendor/ untouched.
  3. Copies, byte for byte:
       repogrant/repogrant/**  -> vendor/repogrant/**   (the detector; 16 files, unchanged)
       LICENSE                 -> vendor/LICENSE         (record copy)
       SEMANTICS.md            -> vendor/SEMANTICS.md    (record copy of the register; not used at run time)
  4. Writes vendor/MANIFEST.json: per file the vendored path, the source path, the git blob SHA-1, the sha256 and
     the size, plus the source repository, commit and tree.
It never writes outside action/vendor/ and never changes --src.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
VENDOR = os.path.join(ACTION, "vendor")

REPOSITORY = "NagaYu/repogrant"
COMMIT = "2da116dc38c34f51ba5231b4ab1f9c7733c70f25"   # main on 2026-11-28 (design §1.2)
TREE = "1f4502103aa1196fe939f8a0000a20143c743dd8"     # repogrant/repogrant/ at COMMIT
RECORD_BLOBS = {"LICENSE": "4086497c494bb42850bc89fdc68c458abeb0c606",
                "SEMANTICS.md": "8b7ff8e339fa6340556e7d923d0aae8fe50b78f6"}
DETECTOR_DIR = "repogrant/repogrant"
DETECTOR_FILES = 16


def git(src, *args):
    return subprocess.run(["git", "-C", src] + list(args), check=True, stdout=subprocess.PIPE).stdout


def blob_sha1(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main(argv):
    if "--src" not in argv:
        sys.exit(__doc__)
    src = argv[argv.index("--src") + 1]
    commit = argv[argv.index("--commit") + 1] if "--commit" in argv else COMMIT
    if commit != COMMIT:
        sys.exit("refusing: --commit %s is not the pinned commit %s (change COMMIT and the design first)"
                 % (commit, COMMIT))
    if git(src, "rev-parse", commit + "^{commit}").decode().strip() != commit:
        sys.exit("commit not found in %s" % src)
    tree = git(src, "rev-parse", "%s:%s" % (commit, DETECTOR_DIR)).decode().strip()
    if tree != TREE:
        sys.exit("tree of %s is %s, expected %s" % (DETECTOR_DIR, tree, TREE))

    entries = []  # (source path, vendored path, blob sha)
    for line in git(src, "ls-tree", "-r", "--full-tree", commit, DETECTOR_DIR + "/").decode().splitlines():
        meta, path = line.split("\t", 1)
        mode, kind, sha = meta.split()
        if kind != "blob" or mode != "100644":
            sys.exit("unexpected entry %r" % line)
        entries.append((path, "repogrant/" + path[len(DETECTOR_DIR) + 1:], sha))
    if len(entries) != DETECTOR_FILES:
        sys.exit("expected %d detector files, found %d" % (DETECTOR_FILES, len(entries)))
    for path, sha in sorted(RECORD_BLOBS.items()):
        got = git(src, "rev-parse", "%s:%s" % (commit, path)).decode().strip()
        if got != sha:
            sys.exit("%s is blob %s, expected %s" % (path, got, sha))
        entries.append((path, path, sha))

    files = []
    payload = {}
    for source, vendored, sha in entries:
        data = git(src, "cat-file", "blob", sha)
        if blob_sha1(data) != sha:
            sys.exit("blob %s does not hash to itself" % sha)
        payload[vendored] = data
        files.append({"path": vendored, "source_path": source, "git_blob_sha1": sha,
                      "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    files.sort(key=lambda f: f["path"])

    if os.path.isdir(VENDOR):
        shutil.rmtree(VENDOR)
    for vendored, data in payload.items():
        dest = os.path.join(VENDOR, *vendored.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
    manifest = {"schema": "repogrant-action.vendor-manifest/v1",
                "source": {"repository": REPOSITORY, "commit": commit, "detector_dir": DETECTOR_DIR,
                           "detector_tree": TREE},
                "files": files}
    with open(os.path.join(VENDOR, "MANIFEST.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print("vendored %d files from %s@%s" % (len(files), REPOSITORY, commit[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
