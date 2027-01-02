"""Pretends to be the agy CLI for tests. Behaviour is picked with FAKE_AGY:
  good (default) valid answers | bad_then_good first scan answer invalid |
  crash_after_first stream process exits after the first scan turn | slow never answers
Supports --version, -p ... --output-format json [--conversation id], and stream-json mode.
"""
import json
import os
import re
import sys
import time
import uuid

MODE = os.environ.get("FAKE_AGY", "good")
LOG = os.environ.get("FAKE_AGY_LOG")


def note(msg):
    if LOG:
        with open(LOG, "a") as f:
            f.write(msg + "\n")


def answer(prompt, state):
    if "SCAN scan_id=" not in prompt and "not valid" not in prompt:
        return '{"ready": true}'
    m = re.search(r"scan_id=([\w-]+)", prompt)
    sid = m.group(1) if m else state.get("last_sid", "")
    state["last_sid"] = sid
    for ref in re.findall(r"@(\S+)", prompt):
        assert os.path.exists(ref), "image missing: " + ref
    state["scans"] = state.get("scans", 0) + 1
    if MODE == "slow" and "SCAN" in prompt:
        time.sleep(30)
    if MODE == "bad_then_good" and state["scans"] == 1:
        return "Sure! Here you go: {\"scan_id\": \"%s\", \"detected_concerns\": \"lots\"}" % sid
    return json.dumps({
        "scan_id": sid,
        "detected_concerns": [{"concern": "oiliness", "confidence": 66, "severity": "mild", "location": "T-zone", "notes": "shine"}],
        "overall_skin_assessment": {"estimated_skin_type": "oily", "overall_condition": "minor_concerns", "hydration_level": "adequate"},
        "analysis_confidence": 70, "image_quality_notes": None,
        "triage": {"severity_tier": "mild", "lesion_estimate": 2, "key_findings": [], "affected_zones": [], "topics_to_discuss": [], "confidence": 60}})


def main(argv):
    if "--version" in argv:
        print("fake-agy 0.0.1")
        return 0
    conv = argv[argv.index("--conversation") + 1] if "--conversation" in argv else None
    if "--input-format" in argv:
        assert "-p" not in argv, "stream mode must not pass -p"
        conv = conv or str(uuid.uuid4())
        note("stream start conv=%s%s" % (conv, " --conversation" if "--conversation" in argv else ""))
        state = {}
        for line in sys.stdin:
            ev = json.loads(line)
            content = ev["message"]["content"]
            text = content if isinstance(content, str) else "".join(b["text"] for b in content)
            reply = answer(text, state)
            print(json.dumps({"event": "step_update", "step_update": {"conversation_id": conv, "step_type": "agent_response", "state": "DONE", "text_delta": reply}}), flush=True)
            print(json.dumps({"event": "result", "result": {"conversation_id": conv, "status": "SUCCESS", "response": reply}}), flush=True)
            already = LOG and os.path.exists(LOG) and "crash" in open(LOG).read()
            if MODE == "crash_after_first" and state.get("scans") == 1 and not already:
                note("crash")
                return 1
        return 0
    prompt = argv[argv.index("-p") + 1]
    conv = conv or str(uuid.uuid4())
    note("oneshot conv=%s" % conv)
    print(json.dumps({"conversation_id": conv, "status": "SUCCESS", "response": answer(prompt, {})}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
