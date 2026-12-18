import { createClientFromRequest } from "npm:@base44/sdk";

// Queues a selfie scan for the Agy reader on the Celure worker.
// The browser has already uploaded the photos with UploadPrivateFile; we store only
// their private URIs and a non-identifying context. Name, email and DOB never go in.
const USER_DAILY_CAP = 3;
const GLOBAL_DAILY_CAP = Number(Deno.env.get('GLOBAL_DAILY_CAP') || 500);
const CONTEXT_KEYS = ['gender', 'skin_concerns', 'aqi_index', 'pm25', 'pm10', 'no2'];

export default async function(req) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me().catch((e) => (e.status === 401 ? null : Promise.reject(e)));
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const { file_uris, context } = await req.json().catch(() => ({}));
    if (!file_uris || typeof file_uris.front !== 'string' || !file_uris.front) {
      return Response.json({ error: 'file_uris.front is required' }, { status: 400 });
    }
    const uris = {};
    for (const k of ['front', 'right', 'left']) {
      const v = file_uris[k];
      if (v == null || v === '') continue;
      if (typeof v !== 'string' || v.length > 500) return Response.json({ error: `file_uris.${k} is invalid` }, { status: 400 });
      uris[k] = v;
    }

    // Only accept files this user can open: signing as the user (not the service role)
    // fails for a private file that belongs to someone else. The worker later signs the
    // same URIs with the service role, so this check is the ownership gate.
    for (const uri of Object.values(uris)) {
      const ok = await base44.integrations.Core.CreateFileSignedUrl({ file_uri: uri, expires_in: 60 })
        .then((r) => !!r?.signed_url).catch(() => false);
      if (!ok) return Response.json({ error: 'One of the photos could not be found. Please retake it.' }, { status: 400 });
    }

    const dayStart = new Date(); dayStart.setUTCHours(0, 0, 0, 0);
    const dayIso = dayStart.toISOString();
    const mine = await base44.entities.ScanJob.filter({ created_by: user.email, created_date: { $gte: dayIso } });
    if (mine.length >= USER_DAILY_CAP) {
      return Response.json({ error: 'Daily scan limit reached (3 per day).' }, { status: 429 });
    }
    const total = await base44.asServiceRole.entities.ScanJob.filter({ created_date: { $gte: dayIso } });
    if (total.length >= GLOBAL_DAILY_CAP) {
      return Response.json({ error: 'Service busy today. Please try again tomorrow.' }, { status: 429 });
    }

    const ctx = {};
    for (const k of CONTEXT_KEYS) {
      const v = context?.[k];
      if (v == null) continue;
      if (k === 'skin_concerns') {
        if (Array.isArray(v)) ctx[k] = v.filter((c) => typeof c === 'string').slice(0, 20).map((c) => c.slice(0, 40));
      } else if (k === 'gender') {
        if (typeof v === 'string') ctx[k] = v.slice(0, 20);
      } else if (typeof v === 'number' && Number.isFinite(v)) {
        ctx[k] = v;
      }
    }

    const scan_id = crypto.randomUUID();
    await base44.entities.ScanJob.create({ scan_id, status: 'queued', file_uris: uris, context: ctx, attempts: 0 });
    return Response.json({ scan_id, status: 'queued' });
  } catch (_e) {
    return Response.json({ error: 'Could not queue your scan. Please try again.' }, { status: 500 });
  }
}
