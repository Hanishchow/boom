import { createClientFromRequest } from "npm:@base44/sdk";

// Worker-only: receives the Agy reader's JSON for one scan, validates it against the
// Celure result schema and stores it on the ScanJob. Same HMAC auth as scan-claim.
const MAX_SKEW_MS = 60 * 1000;

async function verifyWorker(req, raw) {
  const secret = Deno.env.get('CELURE_WORKER_SECRET');
  if (!secret) return false;
  const ts = req.headers.get('x-celure-timestamp') || '';
  const sig = req.headers.get('x-celure-signature') || '';
  if (!ts || !sig || Math.abs(Date.now() - Number(ts)) > MAX_SKEW_MS) return false;
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const mac = new Uint8Array(await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(`${ts}.${raw}`)));
  const expected = Array.from(mac, (b) => b.toString(16).padStart(2, '0')).join('');
  if (expected.length !== sig.length) return false;
  let diff = 0;
  for (let i = 0; i < expected.length; i++) diff |= expected.charCodeAt(i) ^ sig.charCodeAt(i);
  return diff === 0;
}

const CONCERNS = ['acne', 'pigmentation', 'redness', 'texture', 'oiliness', 'dryness', 'enlarged_pores', 'fine_lines'];
const SEVERITY = ['mild', 'moderate', 'severe'];
const SKIN_TYPES = ['dry', 'oily', 'combination', 'normal', 'sensitive'];
const CONDITIONS = ['healthy', 'minor_concerns', 'needs_attention'];
const HYDRATION = ['dehydrated', 'adequate', 'well_hydrated'];
const isInt = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
const isNum = (v, lo, hi) => typeof v === 'number' && Number.isFinite(v) && v >= lo && v <= hi;
const strList = (v) => Array.isArray(v) && v.every((s) => typeof s === 'string' && s.length <= 300);

export function validateResult(r, scanId) {
  if (!r || typeof r !== 'object' || Array.isArray(r)) return 'result is not an object';
  if (r.scan_id !== scanId) return 'scan_id mismatch';
  if (!Array.isArray(r.detected_concerns) || r.detected_concerns.length > 20) return 'detected_concerns';
  for (const c of r.detected_concerns) {
    if (!c || !CONCERNS.includes(c.concern)) return 'concern';
    if (!isInt(c.confidence, 0, 100)) return 'concern confidence';
    if (!SEVERITY.includes(c.severity)) return 'concern severity';
    if (c.location != null && (typeof c.location !== 'string' || c.location.length > 100)) return 'concern location';
    if (c.notes != null && (typeof c.notes !== 'string' || c.notes.length > 200)) return 'concern notes';
  }
  const o = r.overall_skin_assessment;
  if (!o || !SKIN_TYPES.includes(o.estimated_skin_type) || !CONDITIONS.includes(o.overall_condition) || !HYDRATION.includes(o.hydration_level)) return 'overall_skin_assessment';
  if (!isInt(r.analysis_confidence, 0, 100)) return 'analysis_confidence';
  if (r.image_quality_notes != null && (typeof r.image_quality_notes !== 'string' || r.image_quality_notes.length > 500)) return 'image_quality_notes';
  const t = r.triage;
  if (!t || !SEVERITY.includes(t.severity_tier)) return 'triage.severity_tier';
  if (t.lesion_estimate != null && !isInt(t.lesion_estimate, 0, 10000)) return 'triage.lesion_estimate';
  for (const k of ['key_findings', 'affected_zones', 'topics_to_discuss']) if (t[k] != null && !strList(t[k])) return `triage.${k}`;
  if (t.confidence != null && !isNum(t.confidence, 0, 100)) return 'triage.confidence';
  return null;
}

// Keep only the fields the frontend uses, so nothing extra the reader adds gets stored.
function pick(r) {
  return {
    scan_id: r.scan_id,
    detected_concerns: r.detected_concerns.map(({ concern, confidence, severity, location, notes }) => ({ concern, confidence, severity, location: location ?? '', notes: notes ?? '' })),
    overall_skin_assessment: {
      estimated_skin_type: r.overall_skin_assessment.estimated_skin_type,
      overall_condition: r.overall_skin_assessment.overall_condition,
      hydration_level: r.overall_skin_assessment.hydration_level
    },
    analysis_confidence: r.analysis_confidence,
    image_quality_notes: r.image_quality_notes ?? null,
    triage: {
      severity_tier: r.triage.severity_tier,
      lesion_estimate: r.triage.lesion_estimate ?? 0,
      key_findings: r.triage.key_findings || [],
      affected_zones: r.triage.affected_zones || [],
      topics_to_discuss: r.triage.topics_to_discuss || [],
      confidence: r.triage.confidence ?? 0
    }
  };
}

export default async function(req) {
  try {
    const raw = await req.text();
    if (!(await verifyWorker(req, raw))) return Response.json({ error: 'Forbidden' }, { status: 403 });
    const { scan_id, claim_token, ok, result, error, reader_meta } = JSON.parse(raw || '{}');
    if (typeof scan_id !== 'string' || typeof claim_token !== 'string') {
      return Response.json({ error: 'scan_id and claim_token are required' }, { status: 400 });
    }

    const jobs = createClientFromRequest(req).asServiceRole.entities.ScanJob;
    const [job] = await jobs.filter({ scan_id }, '-created_date', 1);
    if (!job) return Response.json({ error: 'unknown scan' }, { status: 404 });
    // The claim token is the authority. A job that status polling timed out while the
    // reader was still working is still accepted, so a late good answer is not thrown away.
    const lateButOurs = job.status === 'failed' && /^worker_(timeout|offline)$/.test(job.error || '');
    if (job.claim_token !== claim_token || !(job.status === 'running' || lateButOurs)) {
      return Response.json({ error: 'stale claim' }, { status: 409 });
    }

    const meta = {};
    if (reader_meta && typeof reader_meta === 'object') {
      for (const k of ['conversation_id', 'latency_ms', 'agy_version', 'turns_in_chat', 'shadow']) {
        if (reader_meta[k] != null) meta[k] = typeof reader_meta[k] === 'string' ? reader_meta[k].slice(0, 200) : reader_meta[k];
      }
    }
    const finished_at = new Date().toISOString();

    if (!ok) {
      await jobs.update(job.id, { status: 'failed', error: String(error || 'reader_failed').slice(0, 200), reader_meta: meta, finished_at });
      return Response.json({ stored: false, status: 'failed' });
    }

    const problem = validateResult(result, scan_id);
    if (problem) {
      await jobs.update(job.id, { status: 'failed', error: `invalid_result: ${problem}`, reader_meta: meta, finished_at });
      return Response.json({ error: `invalid result: ${problem}` }, { status: 422 });
    }

    await jobs.update(job.id, { status: 'done', result: pick(result), reader: 'agy', reader_meta: meta, error: '', finished_at });
    return Response.json({ stored: true, status: 'done' });
  } catch (_e) {
    return Response.json({ error: 'result_failed' }, { status: 500 });
  }
}
