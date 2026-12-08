"""The per-run work directory (under $RUNNER_TEMP) shared by the composite steps, and its files.

  selection.json  internal                         (step ② select)
  report.json     report_version "1.0" verdict      (step ③ detect: the detector's stdout, byte for byte)
  errors.json     internal                         (any step's internal error, read by ④ render)
  licence.json    repogrant.licence-state/v1       (step ① licence; read by select and render, build 3)

The licence state lives in licence.json only, never in report.json (I-2). The tier reaches select and render as an
argument of the entry (the licence step's `tier` output, passed by action.yml); they check it against licence.json.
"""
import json
import os

SELECTION = "selection.json"
REPORT = "report.json"
ERRORS = "errors.json"
LICENCE = "licence.json"


def path(work, name):
    return os.path.join(work, name)


def write_json(work, name, doc):
    tmp = path(work, name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:   # LF on every runner (BR-59)
        json.dump(doc, fh, indent=1, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path(work, name))


def read_json(work, name):
    with open(path(work, name), encoding="utf-8") as fh:
        return json.load(fh)


def record_error(work, step, message):
    errs = errors(work)
    errs.append({"step": step, "message": message})
    write_json(work, ERRORS, errs)


def errors(work):
    try:
        return read_json(work, ERRORS)
    except (OSError, ValueError):
        return []
