import { createClientFromRequest } from "npm:@base44/sdk";

// Owner-only: the browser polls this until its scan is done or failed. If the worker
// has not picked the scan up in time (celureai offline), the scan is failed with
// error "worker_offline" so the browser falls back to the direct analysis path.
const QUEUE_TIMEOUT_MS = Number(Deno.env.get('SCAN_QUEUE_TIMEOUT_MS') || 45000);
const RUNNING_TIMEOUT_MS = 150000;

export default async function(req) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me().catch((e) => (e.status === 401 ? null : Promise.reject(e)));
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const { scan_id } = await req.json().catch(() => ({}));
    if (typeof scan_id !== 'string' || !scan_id) return Response.json({ error: 'scan_id is required' }, { status: 400 });

    // RLS limits this read to the caller's own scans.
    const [job] = await base44.entities.ScanJob.filter({ scan_id, created_by: user.email }, '-created_date', 1);
    if (!job) return Response.json({ error: 'Not found' }, { status: 404 });

    // Queued time counts from submission, running time from the claim.
    const now = Date.now();
    const tooSlow = (job.status === 'queued' && now - Date.parse(job.created_date) > QUEUE_TIMEOUT_MS) ||
                    (job.status === 'running' && job.claimed_at && now - Date.parse(job.claimed_at) > RUNNING_TIMEOUT_MS);
    if (tooSlow) {
      const admin = base44.asServiceRole.entities.ScanJob;
      // Re-read right before writing: if the result landed in between, return it instead.
      const [fresh] = await admin.filter({ id: job.id }, null, 1);
      if (fresh?.status === 'done') return Response.json({ scan_id, status: 'done', reader: fresh.reader, result: fresh.result });
      if (fresh && fresh.status === job.status && fresh.claim_token === job.claim_token) {
        const error = job.status === 'queued' ? 'worker_offline' : 'worker_timeout';
        await admin.update(job.id, { status: 'failed', error, finished_at: new Date().toISOString() });
        return Response.json({ scan_id, status: 'failed', error });
      }
      return Response.json({ scan_id, status: fresh?.status || job.status });
    }

    if (job.status === 'done') return Response.json({ scan_id, status: 'done', reader: job.reader, result: job.result });
    if (job.status === 'failed') return Response.json({ scan_id, status: 'failed', error: job.error || 'failed' });
    return Response.json({ scan_id, status: job.status });
  } catch (_e) {
    return Response.json({ error: 'Could not read scan status.' }, { status: 500 });
  }
}
