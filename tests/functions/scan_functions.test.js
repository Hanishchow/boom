import { assertEquals, assert } from "jsr:@std/assert@1";
import { fakeBase44 } from "./fake_base44.js";
import submitScan from "../../base44/functions/submit-scan/entry.js";
import scanClaim from "../../base44/functions/scan-claim/entry.js";
import scanResult, { validateResult } from "../../base44/functions/scan-result/entry.js";
import scanStatus from "../../base44/functions/scan-status/entry.js";
import saveScan from "../../base44/functions/save-scan/entry.js";

const SECRET = 'test-secret';
Deno.env.set('CELURE_WORKER_SECRET', SECRET);

async function signed(body, { secret = SECRET, ts = Date.now() } = {}) {
  const raw = JSON.stringify(body);
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const mac = new Uint8Array(await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(`${ts}.${raw}`)));
  const sig = Array.from(mac, (b) => b.toString(16).padStart(2, '0')).join('');
  return new Request('http://x', { method: 'POST', body: raw, headers: { 'x-celure-timestamp': String(ts), 'x-celure-signature': sig } });
}
const userReq = (body) => new Request('http://x', { method: 'POST', body: JSON.stringify(body) });

function goodResult(scan_id) {
  return {
    scan_id,
    detected_concerns: [{ concern: 'acne', confidence: 70, severity: 'mild', location: 'chin', notes: 'few papules' }],
    overall_skin_assessment: { estimated_skin_type: 'combination', overall_condition: 'minor_concerns', hydration_level: 'adequate' },
    analysis_confidence: 72,
    image_quality_notes: null,
    triage: { severity_tier: 'mild', lesion_estimate: 6, key_findings: ['comedones'], affected_zones: ['chin'], topics_to_discuss: [], confidence: 70 }
  };
}

Deno.test('full happy path: submit -> claim -> result -> status', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  const sub = await (await submitScan(userReq({ file_uris: { front: 'f1', left: 'l1' }, context: { gender: 'female', skin_concerns: ['acne'], aqi_index: 120, name: 'Leak' } }))).json();
  assertEquals(sub.status, 'queued');
  assertEquals(b.db.ScanJob[0].context.name, undefined, 'identity never stored in context');

  const claimRes = await scanClaim(await signed({ worker_id: 'w1' }));
  assertEquals(claimRes.status, 200);
  const claim = await claimRes.json();
  assertEquals(claim.scan_id, sub.scan_id);
  assert(claim.images.front.startsWith('https://signed.example/'));
  assertEquals(b.db.ScanJob[0].status, 'running');

  const none = await scanClaim(await signed({ worker_id: 'w1' }));
  assertEquals(none.status, 204, 'nothing else queued');

  const res = await scanResult(await signed({ scan_id: claim.scan_id, claim_token: claim.claim_token, ok: true, result: goodResult(claim.scan_id), reader_meta: { conversation_id: 'c1', latency_ms: 9000 } }));
  assertEquals((await res.json()).status, 'done');

  const st = await (await scanStatus(userReq({ scan_id: sub.scan_id }))).json();
  assertEquals(st.status, 'done');
  assertEquals(st.result.triage.severity_tier, 'mild');
});

Deno.test('worker endpoints reject bad or missing signatures', async () => {
  globalThis.__base44 = fakeBase44();
  assertEquals((await scanClaim(await signed({}, { secret: 'wrong' }))).status, 403);
  assertEquals((await scanClaim(await signed({}, { ts: Date.now() - 5 * 60 * 1000 }))).status, 403);
  assertEquals((await scanClaim(new Request('http://x', { method: 'POST', body: '{}' }))).status, 403);
  assertEquals((await scanResult(await signed({}, { secret: 'wrong' }))).status, 403);
});

Deno.test('invalid reader output is rejected and the scan fails', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  await submitScan(userReq({ file_uris: { front: 'f1' } }));
  const claim = await (await scanClaim(await signed({ worker_id: 'w1' }))).json();
  const bad = goodResult(claim.scan_id); bad.triage.severity_tier = 'catastrophic';
  const res = await scanResult(await signed({ scan_id: claim.scan_id, claim_token: claim.claim_token, ok: true, result: bad }));
  assertEquals(res.status, 422);
  assertEquals(b.db.ScanJob[0].status, 'failed');
  const st = await (await scanStatus(userReq({ scan_id: claim.scan_id }))).json();
  assertEquals(st.status, 'failed');
});

Deno.test('stale claim token cannot write a result', async () => {
  globalThis.__base44 = fakeBase44();
  await submitScan(userReq({ file_uris: { front: 'f1' } }));
  const claim = await (await scanClaim(await signed({ worker_id: 'w1' }))).json();
  const res = await scanResult(await signed({ scan_id: claim.scan_id, claim_token: 'nope', ok: true, result: goodResult(claim.scan_id) }));
  assertEquals(res.status, 409);
});

Deno.test('a scan nobody claims fails as worker_offline so the browser falls back', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  const sub = await (await submitScan(userReq({ file_uris: { front: 'f1' } }))).json();
  b.db.ScanJob[0].created_date = new Date(Date.now() - 60000).toISOString();
  const st = await (await scanStatus(userReq({ scan_id: sub.scan_id }))).json();
  assertEquals(st, { scan_id: sub.scan_id, status: 'failed', error: 'worker_offline' });
});

Deno.test('a stalled running scan is re-queued, then failed after 2 attempts', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  await submitScan(userReq({ file_uris: { front: 'f1' } }));
  await scanClaim(await signed({ worker_id: 'w1' }));
  b.db.ScanJob[0].claimed_at = new Date(Date.now() - 4 * 60000).toISOString();
  const again = await scanClaim(await signed({ worker_id: 'w2' }));
  assertEquals(again.status, 200, 're-queued and claimed again');
  assertEquals(b.db.ScanJob[0].attempts, 2);
  b.db.ScanJob[0].claimed_at = new Date(Date.now() - 4 * 60000).toISOString();
  assertEquals((await scanClaim(await signed({ worker_id: 'w3' }))).status, 204);
  assertEquals(b.db.ScanJob[0].status, 'failed');
});

Deno.test('users cannot read other users scans', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  const sub = await (await submitScan(userReq({ file_uris: { front: 'f1' } }))).json();
  const other = fakeBase44({ user: { id: 'u2', email: 'b@x.com' } });
  other.db.ScanJob.push(...b.db.ScanJob);
  globalThis.__base44 = other;
  assertEquals((await scanStatus(userReq({ scan_id: sub.scan_id }))).status, 404);
});

Deno.test('daily cap: 4th scan of the day is refused', async () => {
  globalThis.__base44 = fakeBase44();
  for (let i = 0; i < 3; i++) assertEquals((await submitScan(userReq({ file_uris: { front: 'f' } }))).status, 200);
  assertEquals((await submitScan(userReq({ file_uris: { front: 'f' } }))).status, 429);
});

Deno.test('validateResult catches schema problems', () => {
  const r = goodResult('s1');
  assertEquals(validateResult(r, 's1'), null);
  assertEquals(validateResult(r, 's2'), 'scan_id mismatch');
  assertEquals(validateResult({ ...r, analysis_confidence: 101 }, 's1'), 'analysis_confidence');
  assertEquals(validateResult({ ...r, detected_concerns: [{ concern: 'tattoo', confidence: 5, severity: 'mild' }] }, 's1'), 'concern');
});

Deno.test('save-scan ignores a client-supplied profile_id', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  const res = await (await saveScan(userReq({ profileData: { skin_type: 'oily', id: 'hijack' }, routine: { profile_id: 'victim', steps: [] }, products: [{ profile_id: 'victim', name: 'x' }], historyData: { profile_id: 'victim' } }))).json();
  assert(res.profileId && res.profileId !== 'hijack');
  assertEquals(b.db.SkincareRoutine[0].profile_id, res.profileId);
  assertEquals(b.db.ProductRecommendation[0].profile_id, res.profileId);
  assertEquals(b.db.AnalysisHistory[0].profile_id, res.profileId);
});

Deno.test('submit-scan refuses photos the caller cannot open', async () => {
  globalThis.__base44 = fakeBase44();
  const res = await submitScan(userReq({ file_uris: { front: 'others/their-face.jpg' } }));
  assertEquals(res.status, 400);
});

Deno.test('running timeout counts from the claim, not from submission', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  const sub = await (await submitScan(userReq({ file_uris: { front: 'f1' } }))).json();
  b.db.ScanJob[0].created_date = new Date(Date.now() - 40000).toISOString();
  await scanClaim(await signed({ worker_id: 'w1' }));
  b.db.ScanJob[0].created_date = new Date(Date.now() - 200000).toISOString();
  const st = await (await scanStatus(userReq({ scan_id: sub.scan_id }))).json();
  assertEquals(st.status, 'running');
});

Deno.test('a late but valid answer after a status timeout is still stored', async () => {
  const b = fakeBase44(); globalThis.__base44 = b;
  const sub = await (await submitScan(userReq({ file_uris: { front: 'f1' } }))).json();
  const claim = await (await scanClaim(await signed({ worker_id: 'w1' }))).json();
  b.db.ScanJob[0].claimed_at = new Date(Date.now() - 200000).toISOString();
  assertEquals((await (await scanStatus(userReq({ scan_id: sub.scan_id }))).json()).status, 'failed');
  const res = await scanResult(await signed({ scan_id: claim.scan_id, claim_token: claim.claim_token, ok: true, result: goodResult(claim.scan_id) }));
  assertEquals((await res.json()).status, 'done');
});
