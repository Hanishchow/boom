"""Shadow slot for Celure's own model (Cellur DINOv2-base + LoRA heads).

It sees the same photos as Agy, but its output is only logged, never shown to users.
Until the model is trained on real labels this returns None. To turn it on later,
set CELLUR_SHADOW_CMD to a command that takes image paths and prints one JSON line,
e.g. "python ~/cellur-model/model/predict.py".
"""
import json
import logging
import os
import shlex
import subprocess

log = logging.getLogger("celure.shadow")


def shadow_predict(image_paths, scan_id):
    cmd = os.environ.get("CELLUR_SHADOW_CMD")
    if not cmd:
        return None
    try:
        out = subprocess.run(shlex.split(cmd) + list(image_paths), capture_output=True, text=True, timeout=60)
        pred = json.loads(out.stdout.strip().splitlines()[-1])
        log.info("shadow scan %s: %s", scan_id, json.dumps(pred)[:500])
        return {"ok": True}
    except Exception as e:
        log.warning("shadow scan %s failed: %s", scan_id, e)
        return {"ok": False}
