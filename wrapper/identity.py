"""The identity key of a finding (BUSINESS-PHASE1-DESIGN.md §4.4, R-9). It is shared by SARIF's
`partialFingerprints` (T-3, §3.5) and the semantic diff (T-6), so that both match findings the same way.

  key        = (check, class, tool or "", dimension or "")      -- R3's `tools` is not part of the key (§4.4)
  occurrence = 0-based position among the findings with the same key, in the verdict's `findings` order
               (the detector's sort_key). §4.4 pairs duplicate keys in this order; the SARIF fingerprint includes
               it so that two findings of one run never share a fingerprint (J-22).

Pure functions of the verdict; no clock, no licence data.
"""
import hashlib
import json


def key(f):
    return [str(f.get("check") or ""), str(f.get("class") or ""), str(f.get("tool") or ""),
            str(f.get("dimension") or "")]


def _sha(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def key_sha256(f):
    return _sha(key(f))


def occurrences(findings):
    """[occurrence of each finding], in the given order."""
    seen, out = {}, []
    for f in findings:
        k = tuple(key(f))
        out.append(seen.get(k, 0))
        seen[k] = seen.get(k, 0) + 1
    return out


def fingerprint(f, occurrence):
    return _sha(key(f) + [occurrence])
