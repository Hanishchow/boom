import { createClientFromRequest } from "npm:@base44/sdk";

// Server-side scan save: validates user input, then creates the profile and
// linked records as the authenticated user (RLS scopes every create). This is
// the trust boundary for written scan data — the client no longer creates
// records directly.
function validateProfile(p) {
  const errs = [];
  if (typeof p.name === 'string' && p.name.length > 60) errs.push('name must be 60 chars or fewer');
  if (typeof p.location_city === 'string' && p.location_city.length > 60) errs.push('city must be 60 chars or fewer');
  if (typeof p.allergies === 'string' && p.allergies.length > 200) errs.push('allergies must be 200 chars or fewer');
  if (typeof p.pincode === 'string' && p.pincode && !/^\d{6}$/.test(p.pincode)) errs.push('pincode must be exactly 6 digits');
  return errs;
}

// Keys the client may never set: ownership and linkage are decided here.
const PROTECTED_KEYS = ['id', 'profile_id', 'created_by', 'created_by_id', 'created_date', 'updated_date'];
function clean(obj) {
  const out = { ...(obj || {}) };
  for (const k of PROTECTED_KEYS) delete out[k];
  return out;
}

export default async function(req) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me().catch((e) => (e.status === 401 ? null : Promise.reject(e)));
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const { profileData, routine, products = [], historyData } = await req.json().catch(() => ({}));
    if (!profileData || typeof profileData !== 'object') {
      return Response.json({ error: 'profileData is required' }, { status: 400 });
    }

    const errs = validateProfile(profileData);
    if (errs.length) return Response.json({ error: errs.join('; ') }, { status: 400 });

    const savedProfile = await base44.entities.SkinProfile.create(clean(profileData));

    if (routine) {
      await base44.entities.SkincareRoutine.create({
        ...clean(routine),
        generated_date: routine.generated_date || new Date().toISOString().split('T')[0],
        profile_id: savedProfile.id
      });
    }

    for (const product of products) {
      await base44.entities.ProductRecommendation.create({ ...clean(product), profile_id: savedProfile.id });
    }

    if (historyData) {
      await base44.entities.AnalysisHistory.create({ ...clean(historyData), profile_id: savedProfile.id });
    }

    return Response.json({ profileId: savedProfile.id });
  } catch (error) {
    return Response.json({ error: 'Could not save your scan. Please try again.' }, { status: 500 });
  }
}