"""Score Agy answers against ACNE04 grades (all images) and Label Studio dots (annotated tasks).

  python eval/score.py --runs runs/v1 [--tasks eval-data/tasks_p1.json ...] > runs/v1/report.md

ACNE04 grade from the file name (levleN_*): 0 = 1-5 lesions, 1 = 6-20, 2 = 21-50, 3 = >50 (Hayashi).
Expected Celure triage tier: grade 0-1 -> mild, 2 -> moderate, 3 -> severe.
"""
import argparse
import glob
import json
import math
import os
import re
from collections import Counter, defaultdict

TIER = {0: "mild", 1: "mild", 2: "moderate", 3: "severe"}
TIERS = ["mild", "moderate", "severe"]


def grade_of(name):
    m = re.match(r"lev(?:le|el)(\d)", name)
    return int(m.group(1)) if m else None


def count_bin(n):
    if n is None:
        return None
    return 0 if n <= 5 else 1 if n <= 20 else 2 if n <= 50 else 3


def qwk(a, b, k):
    n = len(a)
    if n == 0:
        return float("nan")
    O = [[0] * k for _ in range(k)]
    for x, y in zip(a, b):
        O[x][y] += 1
    ha, hb = Counter(a), Counter(b)
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = (i - j) ** 2 / (k - 1) ** 2
            E = ha[i] * hb[j] / n
            num += w * O[i][j]
            den += w * E
    return 1 - num / den if den else float("nan")


def load_gt_dots(task_files):
    gt = {}
    for f in task_files:
        data = json.load(open(f, encoding="utf-8"))
        tasks = data.get("tasks", data) if isinstance(data, dict) else data
        for t in tasks:
            anns = [a for a in t.get("annotations", []) if not a.get("was_cancelled")]
            if not anns:
                continue
            img = os.path.basename(str((t.get("data") or {}).get("image", "")).split("?d=")[-1])
            regions = []
            for r in anns[0].get("result", []):
                v = r.get("value", {})
                labels = v.get("keypointlabels") or v.get("rectanglelabels") or []
                if not labels or "x" not in v:
                    continue
                x, y = v["x"], v["y"]
                if "rectanglelabels" in v and "height" in v:
                    x, y = x + v["width"] / 2, y + v["height"] / 2
                regions.append({"label": labels[0], "x": x, "y": y})
            gt[img] = regions
    return gt


def norm(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--tasks", nargs="*", default=[])
    ap.add_argument("--radius", type=float, default=7.0, help="match radius in percent of image size")
    a = ap.parse_args()

    recs = [json.load(open(f, encoding="utf-8")) for f in sorted(glob.glob(os.path.join(a.runs, "*.r*.json")))]
    first = [r for r in recs if r["repeat"] == 0]
    ok = [r for r in first if r["ok"]]
    print("# Agy eval: %s\n" % a.runs)
    print("- images: %d, valid answers: %d (%.0f%%), corrected once: %d" % (
        len(first), len(ok), 100 * len(ok) / max(1, len(first)), sum(1 for r in first if r.get("corrected"))))
    secs = sorted(r["seconds"] for r in first)
    if secs:
        print("- seconds per image: median %.0f, max %.0f" % (secs[len(secs) // 2], secs[-1]))

    rows = [(grade_of(r["image"]), r) for r in ok if grade_of(r["image"]) is not None]
    exp = [TIERS.index(TIER[g]) for g, _ in rows]
    got = [TIERS.index(r["result"]["triage"]["severity_tier"]) for _, r in rows]
    if rows:
        acc = sum(e == g for e, g in zip(exp, got)) / len(rows)
        print("- triage tier vs ACNE04 grade: accuracy %.0f%%, QWK %.2f" % (100 * acc, qwk(exp, got, 3)))
        under = sum(1 for e, g in zip(exp, got) if g < e)
        print("- under-called (dangerous direction): %d, over-called: %d" % (under, sum(1 for e, g in zip(exp, got) if g > e)))
        gb = [(g, count_bin(r["result"]["triage"].get("lesion_estimate"))) for g, r in rows]
        gb = [(g, b) for g, b in gb if b is not None]
        print("- lesion count bin vs ACNE04 grade: exact %.0f%%, QWK %.2f\n" % (
            100 * sum(g == b for g, b in gb) / max(1, len(gb)), qwk([g for g, _ in gb], [b for _, b in gb], 4)))
        print("Tier confusion (rows = expected from grade, cols = Agy):\n")
        print("| expected \\ agy | " + " | ".join(TIERS) + " |\n|---|---|---|---|")
        for i, t in enumerate(TIERS):
            print("| %s | %s |" % (t, " | ".join(str(sum(1 for e, g in zip(exp, got) if e == i and g == j)) for j in range(3))))
        print("\nPer grade: median lesion_estimate\n")
        by = defaultdict(list)
        for g, r in rows:
            by[g].append(r["result"]["triage"].get("lesion_estimate") or 0)
        for g in sorted(by):
            v = sorted(by[g])
            print("- grade %d (n=%d): median %s, range %s-%s" % (g, len(v), v[len(v) // 2], v[0], v[-1]))

    # consistency across repeats
    rep = defaultdict(list)
    for r in recs:
        if r["ok"]:
            rep[r["image"]].append(r["result"]["triage"]["severity_tier"])
    multi = {k: v for k, v in rep.items() if len(v) > 1}
    if multi:
        same = sum(1 for v in multi.values() if len(set(v)) == 1)
        print("\n- repeat consistency: same tier on %d of %d images" % (same, len(multi)))

    gt = load_gt_dots(a.tasks) if a.tasks else {}
    if gt:
        print("\n## Spots vs Label Studio annotations (radius %.0f%%)\n" % a.radius)
        for img, regions in gt.items():
            r = next((x for x in ok if x["image"] == img), None)
            if not r:
                print("- %s: no valid Agy answer" % img)
                continue
            spots = r["result"].get("spots") or []
            used, hit, hit_label = set(), 0, 0
            for g in regions:
                best, bd = None, 1e9
                for i, s in enumerate(spots):
                    if i in used:
                        continue
                    d = math.hypot(s.get("x", -99) - g["x"], s.get("y", -99) - g["y"])
                    if d < bd:
                        best, bd = i, d
                if best is not None and bd <= a.radius:
                    used.add(best)
                    hit += 1
                    hit_label += norm(spots[best].get("label")) == norm(g["label"])
            print("- %s: %d annotated marks, %d Agy spots; recall %d/%d, precision %d/%d, same label %d" % (
                img, len(regions), len(spots), hit, len(regions), hit, len(spots), hit_label))
            print("  - annotated: %s" % dict(Counter(g["label"] for g in regions)))
            print("  - agy: %s" % dict(Counter(s.get("label") for s in spots)))

    print("\n## Misses (expected tier != Agy tier)\n")
    for (g, r), e, o in zip(rows, exp, got):
        if e != o:
            t = r["result"]["triage"]
            print("- %s grade %d: final %s (reader said %s), counts %s, flags %s, why: %s" % (
                r["image"], g, t["severity_tier"], t.get("reader_tier"), r["result"].get("lesion_counts"),
                r["result"].get("red_flags"), "; ".join(t.get("tier_reasons") or [])[:200]))


if __name__ == "__main__":
    main()
