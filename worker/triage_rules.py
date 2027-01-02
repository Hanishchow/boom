"""Deterministic triage guardrail.

Agy counts and flags; this code decides the tier, so the same counts always give the same
tier no matter how the reader words it. Thresholds follow the Celure triage guide and the
Hayashi acne counts. The medical team can change them here (one place).
"""

RED_FLAGS = {"nodule_or_cyst", "infection_signs", "suspicious_lesion",
             "widespread_intense_inflammation", "heavy_spread_jaw_neck"}

SEVERE_TOTAL = 50          # more than this many acne lesions ...
SEVERE_MIN_INFLAMMATORY = 15  # ... of which at least this many inflamed -> severe
MODERATE_TOTAL = 20        # more than this many acne lesions -> at least moderate
MODERATE_INFLAMMATORY = 17  # this many inflamed lesions -> at least moderate
SCARS_WITH_ACTIVE = (8, 12)  # >=8 atrophic scars with >=12 inflamed lesions -> at least moderate
# v4 thresholds were fitted on 44 ACNE04 images (v3 run): 84% tier agreement, 1 grade-3 image
# read as moderate. Checked on a separate held-out set before use. The medical team owns these numbers.


def decide(counts, red_flags, zones_with_inflammation=0):
    """Return (tier, reasons). counts: comedones, inflammatory, nodules, atrophic_scars."""
    c = {k: int(counts.get(k) or 0) for k in ("comedones", "inflammatory", "nodules", "atrophic_scars")}
    total = c["comedones"] + c["inflammatory"] + c["nodules"]
    flags = [f for f in (red_flags or []) if f in RED_FLAGS]
    if c["nodules"] > 0 and "nodule_or_cyst" not in flags:
        flags.append("nodule_or_cyst")
    if flags:
        return "severe", ["red flag: " + ", ".join(sorted(set(flags)))]
    if total > SEVERE_TOTAL and c["inflammatory"] >= SEVERE_MIN_INFLAMMATORY:
        return "severe", ["%d acne lesions, %d inflamed" % (total, c["inflammatory"])]
    reasons = []
    if total > MODERATE_TOTAL:
        reasons.append("%d acne lesions" % total)
    if c["inflammatory"] >= MODERATE_INFLAMMATORY:
        reasons.append("%d inflamed lesions" % c["inflammatory"])
    if c["atrophic_scars"] >= SCARS_WITH_ACTIVE[0] and c["inflammatory"] >= SCARS_WITH_ACTIVE[1]:
        reasons.append("scarring with active inflammation")
    if reasons:
        return "moderate", reasons
    return "mild", ["%d acne lesions, no red flags" % total]


def enforce(result):
    """Overwrite result.triage.severity_tier and lesion_estimate from the reader's counts.
    Keeps the reader's own tier in triage.reader_tier for audit. No-op without lesion_counts."""
    lc = result.get("lesion_counts")
    if not isinstance(lc, dict):
        return result
    t = result.setdefault("triage", {})
    zones = lc.get("zones_with_inflammation") or 0
    tier, reasons = decide(lc, result.get("red_flags") or [], zones)
    t["reader_tier"] = t.get("severity_tier")
    t["severity_tier"] = tier
    t["tier_reasons"] = reasons
    t["lesion_estimate"] = int(lc.get("comedones") or 0) + int(lc.get("inflammatory") or 0) + int(lc.get("nodules") or 0)
    return result
