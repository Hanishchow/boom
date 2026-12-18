"""Validator for the Celure scan result. Mirrors base44/functions/scan-result/entry.js."""

CONCERNS = {"acne", "pigmentation", "redness", "texture", "oiliness", "dryness", "enlarged_pores", "fine_lines"}
SEVERITY = {"mild", "moderate", "severe"}
SKIN_TYPES = {"dry", "oily", "combination", "normal", "sensitive"}
CONDITIONS = {"healthy", "minor_concerns", "needs_attention"}
HYDRATION = {"dehydrated", "adequate", "well_hydrated"}


def _is_int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _is_num(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _str_list(v):
    return isinstance(v, list) and all(isinstance(s, str) and len(s) <= 300 for s in v)


def validate(r, scan_id):
    """Return None when valid, else a short description of the first problem."""
    if not isinstance(r, dict):
        return "result is not an object"
    if r.get("scan_id") != scan_id:
        return "scan_id must be exactly %r" % scan_id
    dc = r.get("detected_concerns")
    if not isinstance(dc, list) or len(dc) > 20:
        return "detected_concerns must be a list (max 20)"
    for c in dc:
        if not isinstance(c, dict) or c.get("concern") not in CONCERNS:
            return "concern must be one of %s" % sorted(CONCERNS)
        if not _is_int(c.get("confidence"), 0, 100):
            return "concern confidence must be an integer 0-100"
        if c.get("severity") not in SEVERITY:
            return "concern severity must be mild, moderate or severe"
        if c.get("location") is not None and (not isinstance(c["location"], str) or len(c["location"]) > 100):
            return "concern location must be a string of at most 100 chars"
        if c.get("notes") is not None and (not isinstance(c["notes"], str) or len(c["notes"]) > 200):
            return "concern notes must be a string of at most 200 chars"
    o = r.get("overall_skin_assessment")
    if not isinstance(o, dict) or o.get("estimated_skin_type") not in SKIN_TYPES \
            or o.get("overall_condition") not in CONDITIONS or o.get("hydration_level") not in HYDRATION:
        return "overall_skin_assessment has a missing or invalid field"
    if not _is_int(r.get("analysis_confidence"), 0, 100):
        return "analysis_confidence must be an integer 0-100"
    q = r.get("image_quality_notes")
    if q is not None and (not isinstance(q, str) or len(q) > 500):
        return "image_quality_notes must be a string or null"
    t = r.get("triage")
    if not isinstance(t, dict) or t.get("severity_tier") not in SEVERITY:
        return "triage.severity_tier must be mild, moderate or severe"
    if t.get("lesion_estimate") is not None and not _is_int(t["lesion_estimate"], 0, 10000):
        return "triage.lesion_estimate must be a non-negative integer"
    for k in ("key_findings", "affected_zones", "topics_to_discuss"):
        if t.get(k) is not None and not _str_list(t[k]):
            return "triage.%s must be a list of strings" % k
    if t.get("confidence") is not None and not _is_num(t["confidence"], 0, 100):
        return "triage.confidence must be 0-100"
    spots = r.get("spots")
    if spots is not None:
        if not isinstance(spots, list) or len(spots) > 200:
            return "spots must be a list (max 200)"
        for sp in spots:
            if not isinstance(sp, dict) or not isinstance(sp.get("label"), str) or len(sp["label"]) > 60:
                return "each spot needs a label string"
            if not (_is_num(sp.get("x"), 0, 100) and _is_num(sp.get("y"), 0, 100)):
                return "spot x and y must be percentages 0-100 of the image width and height"
            if sp.get("severity") is not None and not _is_int(sp["severity"], 1, 3):
                return "spot severity must be 1, 2 or 3"
    lc = r.get("lesion_counts")
    if lc is not None:
        if not isinstance(lc, dict):
            return "lesion_counts must be an object"
        for k in ("comedones", "inflammatory", "nodules", "atrophic_scars", "zones_with_inflammation"):
            if lc.get(k) is not None and not _is_int(lc[k], 0, 2000):
                return "lesion_counts.%s must be a non-negative integer" % k
    rf = r.get("red_flags")
    if rf is not None and (not isinstance(rf, list) or not all(isinstance(x, str) for x in rf)):
        return "red_flags must be a list of strings"
    fz = r.get("fitzpatrick")
    if fz is not None and not _is_int(fz, 1, 6):
        return "fitzpatrick must be an integer 1-6 or null"
    return None


def extract_json(text):
    """Pull the first JSON object out of a reader reply (handles code fences and chatter)."""
    import json
    import re

    text = (text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except ValueError:
            pass
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in reply")
