import { createClientFromRequest } from "npm:@base44/sdk";

// Saves the user's name (and email when not signed in) onto their profile.
// Validates input server-side and verifies ownership via RLS (a non-owner's
// get returns 404). The client never writes the profile directly.
export default async function(req) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me().catch((e) => (e.status === 401 ? null : Promise.reject(e)));
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const { profileId, name, email } = await req.json().catch(() => ({}));
    if (!profileId) return Response.json({ error: 'profileId is required' }, { status: 400 });

    if (typeof name !== 'string' || !name.trim() || name.length > 60) {
      return Response.json({ error: 'Please enter a valid name (1–60 characters).' }, { status: 400 });
    }
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return Response.json({ error: 'Please enter a valid email.' }, { status: 400 });
    }

    // RLS scopes this read to the owner; a non-owner gets 404 → 404 response.
    const profile = await base44.entities.SkinProfile.get(profileId).catch((e) => (e.status === 404 ? null : Promise.reject(e)));
    if (!profile) return Response.json({ error: 'Profile not found.' }, { status: 404 });

    const update = { name: name.trim() };
    if (email) update.email = email.trim();
    await base44.entities.SkinProfile.update(profileId, update);

    return Response.json({ ok: true, name: update.name, email: update.email || profile.email });
  } catch (error) {
    return Response.json({ error: 'Could not save your details. Please try again.' }, { status: 500 });
  }
}