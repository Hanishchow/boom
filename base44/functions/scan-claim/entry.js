import { createClientFromRequest } from "npm:@base44/sdk";

// Worker-only: hands the oldest queued scan to the Celure worker, with 5-minute
// signed URLs for the photos. Authenticated by an HMAC over the request body.
const STALE_RUNNING_MS = 3 * 60 * 1000;
const MAX_ATTEMPTS = 2;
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

export default async function(req) {
  try {
    const raw = await req.text();
    if (!(await verifyWorker(req, raw))) return Response.json({ error: 'Forbidden' }, { status: 403 });
    const { worker_id = 'worker' } = JSON.parse(raw || '{}');

    // No user on this request: everything runs with the app's service role.
    const admin = createClientFromRequest(req).asServiceRole;
    const jobs = admin.entities.ScanJob;

    // Re-queue scans whose worker went quiet; fail them after MAX_ATTEMPTS.
    const running = await jobs.filter({ status: 'running' });
    const now = Date.now();
    for (const seen of running) {
      if (seen.claimed_at && now - Date.parse(seen.claimed_at) > STALE_RUNNING_MS) {
        // Re-read right before writing so a result that just landed is not overwritten.
        const [j] = await jobs.filter({ id: seen.id }, null, 1);
        if (!j || j.status !== 'running' || j.claim_token !== seen.claim_token) continue;
        if ((j.attempts || 0) >= MAX_ATTEMPTS) {
          await jobs.update(j.id, { status: 'failed', error: 'worker_timeout', finished_at: new Date().toISOString() });
        } else {
          await jobs.update(j.id, { status: 'queued' });
        }
      }
    }

    const queued = await jobs.filter({ status: 'queued' }, 'created_date', 1);
    if (!queued.length) return new Response(null, { status: 204 });
    const job = queued[0];

    const claim_token = crypto.randomUUID();
    await jobs.update(job.id, {
      status: 'running', claim_token, worker_id: String(worker_id).slice(0, 60),
      claimed_at: new Date().toISOString(), attempts: (job.attempts || 0) + 1
    });
    // Base44 has no compare-and-swap, so confirm the claim is ours before handing out
    // photo links. If another worker overwrote it, the last writer keeps the job.
    const [mine] = await jobs.filter({ id: job.id }, null, 1);
    if (!mine || mine.claim_token !== claim_token) return new Response(null, { status: 204 });

    const images = {};
    const core = admin.integrations.Core;
    for (const [angle, uri] of Object.entries(job.file_uris || {})) {
      if (!uri) continue;
      const signed = await core.CreateFileSignedUrl({ file_uri: uri, expires_in: 300 });
      if (signed?.signed_url) images[angle] = signed.signed_url;
    }
    if (!images.front) {
      await jobs.update(job.id, { status: 'failed', error: 'no_front_image', finished_at: new Date().toISOString() });
      return new Response(null, { status: 204 });
    }

    return Response.json({ scan_id: job.scan_id, claim_token, context: job.context || {}, images });
  } catch (_e) {
    return Response.json({ error: 'claim_failed' }, { status: 500 });
  }
}
