import { createClientFromRequest } from "npm:@base44/sdk";

// Contact form: server-side rate-limit (3/hour per IP), honeypot bot check,
// input validation, then sends via the platform email integration. The message
// is never rendered back into the page as HTML.
const rateLimitMap = new Map();
const WINDOW_MS = 60 * 60 * 1000;
const MAX_PER_HOUR = 3;

export default async function(req) {
  try {
    const ip = (req.headers.get('x-forwarded-for') || '').split(',')[0].trim() || 'unknown';
    const now = Date.now();
    const hits = (rateLimitMap.get(ip) || []).filter((t) => now - t < WINDOW_MS);
    if (hits.length >= MAX_PER_HOUR) {
      return Response.json({ error: 'Too many messages. Please try again later.' }, { status: 429 });
    }
    hits.push(now);
    rateLimitMap.set(ip, hits);

    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me().catch((e) => (e.status === 401 ? null : Promise.reject(e)));
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const { name, email, message, website } = await req.json().catch(() => ({}));
    // Honeypot: a bot fills the hidden "website" field. Silently accept.
    if (website) return Response.json({ ok: true });

    if (typeof name !== 'string' || !name.trim() || name.length > 60) {
      return Response.json({ error: 'Please enter a valid name.' }, { status: 400 });
    }
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return Response.json({ error: 'Please enter a valid email.' }, { status: 400 });
    }
    if (typeof message !== 'string' || !message.trim() || message.length > 2000) {
      return Response.json({ error: 'Please enter a message (up to 2000 characters).' }, { status: 400 });
    }

    await base44.asServiceRole.integrations.Core.SendEmail({
      to: 'celureskincareai@gmail.com',
      subject: `Contact form message from ${name.trim()}`,
      body: `Name: ${name.trim()}\nEmail: ${email}\n\n${message.trim()}`
    });

    return Response.json({ ok: true });
  } catch (error) {
    return Response.json({ error: 'Could not send your message right now. Please email us directly.' }, { status: 500 });
  }
}