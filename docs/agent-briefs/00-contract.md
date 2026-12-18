# Celure scan contract (shared by every agent)

Plan: https://claude.ai/artifact/GuBLkS2i7BMGq8rhvsUqEg (sections 3 and 5). Repo: Hanishchow/boom.
Rules for all agents: work only in your own worktree and branch. Never push, never deploy, never touch
Base44/Vercel/Anthropic secrets, never read ~/cellur-model/work or any real derm photos. When done, write
REPORT.md in your worktree: what changed, how you tested, open questions.

## ScanJob entity (base44/entities/ScanJob.jsonc)
- scan_id (uuid), status: queued | running | done | failed
- file_uris: {front, right?, left?}  (Base44 private file URIs)
- context: {gender, skin_concerns[], aqi_index, pm25, pm10, no2}   (no name, email, dob)
- claimed_at, finished_at, attempts (int), error (string|null)
- result (object|null, schema below), reader: "agy" | "claude-fallback"
- created_by is the owner (RLS: owner reads own; worker functions use service role)

## Functions
- POST submit-scan (user auth) body {file_uris, context} -> {scan_id, status:"queued"}
  Enforce 3 scans/user/day (filter by created_by = user.email) and GLOBAL_DAILY_CAP (env, default 500).
- POST scan-claim (header X-Celure-Worker: HMAC-SHA256(body, CELURE_WORKER_SECRET)) body {worker_id}
  -> 204 if none, else {scan_id, context, images:{front,right,left} as 5-minute signed URLs}. Marks running,
  claimed_at=now, attempts+=1. Jobs running > 3 min are re-queued (max 2 attempts, then failed).
- POST scan-result (same HMAC) body {scan_id, ok:true, result} or {scan_id, ok:false, error}
  Validates result against the schema. ok:false or invalid -> job failed; the BROWSER then runs the direct
  analyze-skin + triage-severity path (it still holds the photos). A late valid answer for a job that
  scan-status timed out is still stored (claim token is the authority).
- GET/POST scan-status (user auth, owner only) {scan_id} -> {status, result?, reader?}
- If a job stays queued > 45 s (worker offline) or running > 150 s after its claim, scan-status fails it
  and the browser falls back.
- Known limits (Base44 has no transactions): claim is confirmed by read-after-write, not compare-and-swap;
  daily caps can be overrun by a few parallel submits. Fine for one worker; revisit before scaling out.
- submit-scan signs each file URI as the user first; this relies on Base44 refusing to sign another
  user's private file. Verify that once on the live app.

## Result schema
{ scan_id,
  detected_concerns: [{concern: acne|pigmentation|redness|texture|oiliness|dryness|enlarged_pores|fine_lines,
                       confidence: 0-100 int, severity: mild|moderate|severe, location: str<=100, notes: str<=200}],
  overall_skin_assessment: {estimated_skin_type: dry|oily|combination|normal|sensitive,
                            overall_condition: healthy|minor_concerns|needs_attention,
                            hydration_level: dehydrated|adequate|well_hydrated},
  analysis_confidence: 0-100 int, image_quality_notes: str|null,
  triage: {severity_tier: mild|moderate|severe, lesion_estimate: int, key_findings: [str],
           affected_zones: [str], topics_to_discuss: [str], confidence: 0-100} }
A copy as JSON Schema lives in briefs/result.schema.json.
