import { base44 } from '@/api/base44Client';

// Agy scan pipeline (docs/agent-briefs/00-contract.md).
// The browser queues the scan, the Celure worker has the Agy reader look at the photos,
// and the browser polls until the result is stored. Any failure returns null so the
// caller can fall back to the direct analyze-skin + triage-severity path.

export const AGY_READER_ENABLED = import.meta.env.VITE_SCAN_READER === 'agy';

const POLL_MS = 2000;
const MAX_WAIT_MS = 120000;

const unwrap = (res) => res?.data ?? res;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function runAgyScan({ fileUris, context, onProgress }) {
  if (!fileUris?.front) return null;
  let scanId;
  try {
    const queued = unwrap(await base44.functions.invoke('submit-scan', { file_uris: fileUris, context }));
    scanId = queued?.scan_id;
    if (!scanId) return null;
  } catch (e) {
    console.warn('submit-scan failed, using direct analysis', e);
    return null;
  }

  const started = Date.now();
  while (Date.now() - started < MAX_WAIT_MS) {
    await sleep(POLL_MS);
    let status;
    try {
      status = unwrap(await base44.functions.invoke('scan-status', { scan_id: scanId }));
    } catch (e) {
      console.warn('scan-status failed', e);
      continue;
    }
    if (status?.status === 'running') onProgress?.('AI reading your photos...');
    if (status?.status === 'done' && status.result) return splitResult(status.result);
    if (status?.status === 'failed') {
      console.warn('Agy scan failed:', status.error);
      return null;
    }
  }
  return null;
}

// One Agy answer covers both what analyze-skin and triage-severity used to return.
// Below this the reader could not judge the photos (blur, dark, not a face), so its
// findings are not used and the user gets questionnaire-based results instead.
export const MIN_USABLE_CONFIDENCE = 20;

export function splitResult(r) {
  const unusable = (r.analysis_confidence ?? 0) < MIN_USABLE_CONFIDENCE;
  const imageAnalysis = unusable ? null : {
    detected_concerns: r.detected_concerns || [],
    overall_skin_assessment: r.overall_skin_assessment || {},
    analysis_confidence: r.analysis_confidence ?? null,
    image_quality_notes: r.image_quality_notes ?? null
  };
  const t = r.triage || {};
  const triageResult = {
    severity_tier: t.severity_tier || 'mild',
    lesion_estimate: t.lesion_estimate ?? 0,
    key_findings: t.key_findings || [],
    affected_zones: t.affected_zones || [],
    topics_to_discuss: t.topics_to_discuss || [],
    confidence: t.confidence ?? 0,
    scan_date: new Date().toISOString()
  };
  if (unusable) {
    Object.assign(triageResult, { severity_tier: 'mild', lesion_estimate: 0, key_findings: [], affected_zones: [], confidence: 0 });
  }
  return { imageAnalysis, triageResult, unusable, qualityNotes: r.image_quality_notes ?? null };
}
