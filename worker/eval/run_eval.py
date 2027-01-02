"""Run the Agy reader over a folder of labelled images and save every answer.

  python eval/run_eval.py --images DIR --out runs/v1 [--guidelines guidelines.md] [--limit 90]
                          [--mode fresh|stream] [--repeat 1]

Each image is read exactly like a live scan (same prompt builder as the worker), as the
front photo of one scan. Answers go to OUT/<image>.r<k>.json with timing and validity.
Images are copied into the Agy workspace for the read and deleted right after.
"""
import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER = os.path.dirname(HERE)
sys.path.insert(0, WORKER)

from agy_session import AgyError, AgySession  # noqa: E402
from celure_worker import build_prompt, read_answer, seed_text, Config  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--guidelines", default=os.path.join(WORKER, "guidelines.md"))
    ap.add_argument("--casebook", default=os.path.join(WORKER, "casebook.md"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", nargs="*", help="only these file names")
    ap.add_argument("--mode", default="fresh", choices=["fresh", "stream", "oneshot"])
    ap.add_argument("--repeat", type=int, default=1, help="read each image k times (consistency check)")
    ap.add_argument("--agy", default=os.environ.get("AGY_BIN", "agy"))
    ap.add_argument("--timeout", type=float, default=120)
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    cfg = Config(dict(os.environ, CELURE_GUIDELINES=a.guidelines, CELURE_CASEBOOK=a.casebook))
    ws = os.path.join(WORKER, "agy-workspace")
    os.makedirs(os.path.join(ws, "scans"), exist_ok=True)
    session = AgySession(a.agy, ws, seed_text(cfg), mode=a.mode, turn_timeout=a.timeout,
                         rotate_after=10 ** 9, rotate_hours=10 ** 6)
    names = sorted(n for n in os.listdir(a.images) if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
    if a.only:
        names = [n for n in names if n in set(a.only)]
    if a.limit:
        names = names[:a.limit]
    print("agy %s, %d images, mode %s, guidelines %s" % (session.version, len(names), a.mode, a.guidelines))

    for k in range(a.repeat):
        for i, name in enumerate(names):
            out_path = os.path.join(a.out, "%s.r%d.json" % (name, k))
            if os.path.exists(out_path):
                continue
            scan_id = "eval-%s-r%d" % (os.path.splitext(name)[0], k)
            d = os.path.join(ws, "scans", scan_id)
            os.makedirs(d, exist_ok=True)
            ext = os.path.splitext(name)[1].lower()
            shutil.copy(os.path.join(a.images, name), os.path.join(d, "front" + ext))
            job = {"scan_id": scan_id, "context": {}}
            rel = {"front": "scans/%s/front%s" % (scan_id, ext)}
            t0 = time.time()
            rec = {"image": name, "repeat": k, "scan_id": scan_id}
            try:
                text, structured = session.ask(build_prompt(job, rel))
                result, problem = read_answer(text, structured, scan_id)
                if problem:
                    text, structured = session.correct(problem)
                    result, problem = read_answer(text, structured, scan_id)
                    rec["corrected"] = True
                rec.update(ok=problem is None, problem=problem, result=result, raw=None if result else text[:4000])
            except AgyError as e:
                rec.update(ok=False, problem="agy: %s" % e, result=None)
            finally:
                shutil.rmtree(d, ignore_errors=True)
            rec["seconds"] = round(time.time() - t0, 1)
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1)
            r = rec.get("result") or {}
            print("[%d/%d r%d] %s ok=%s tier=%s lesions=%s spots=%s %.0fs" % (
                i + 1, len(names), k, name, rec["ok"], (r.get("triage") or {}).get("severity_tier"),
                (r.get("triage") or {}).get("lesion_estimate"), len(r.get("spots") or []), rec["seconds"]), flush=True)
    session.close()


if __name__ == "__main__":
    main()
