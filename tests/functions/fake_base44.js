// In-memory Base44 with just enough of the entities/integrations API for the scan functions.
function matches(rec, q) {
  return Object.entries(q || {}).every(([k, v]) => {
    if (v && typeof v === 'object' && '$gte' in v) return (rec[k] || '') >= v.$gte;
    return rec[k] === v;
  });
}
function table(rows, owner) {
  return {
    rows,
    async filter(q, sort, limit) {
      let out = rows.filter((r) => matches(r, q) && (!owner || r.created_by === owner));
      if (sort) {
        const desc = sort.startsWith('-'); const key = sort.replace(/^-/, '');
        out = [...out].sort((a, b) => (a[key] < b[key] ? -1 : 1) * (desc ? -1 : 1));
      }
      return limit ? out.slice(0, limit) : out;
    },
    async count(q) { return (await this.filter(q)).length; },
    async create(data) {
      const rec = { ...data, id: crypto.randomUUID(), created_by: owner || 'service', created_date: new Date().toISOString() };
      rows.push(rec); return rec;
    },
    async update(id, patch) { const r = rows.find((x) => x.id === id); Object.assign(r, patch); return r; }
  };
}
export function fakeBase44({ user = { id: 'u1', email: 'a@x.com' } } = {}) {
  const db = { ScanJob: [], SkinProfile: [], SkincareRoutine: [], ProductRecommendation: [], AnalysisHistory: [] };
  const mk = (owner) => Object.fromEntries(Object.entries(db).map(([k, rows]) => [k, table(rows, owner)]));
  return {
    db,
    auth: { me: async () => { if (!user) { const e = new Error('no'); e.status = 401; throw e; } return user; } },
    entities: mk(user?.email),
    integrations: { Core: { CreateFileSignedUrl: async ({ file_uri }) => {
      if (String(file_uri).startsWith('others/')) throw new Error('forbidden');
      return { signed_url: `https://signed.example/${file_uri}` };
    } } },
    asServiceRole: {
      entities: mk(null),
      integrations: { Core: { CreateFileSignedUrl: async ({ file_uri }) => ({ signed_url: `https://signed.example/${file_uri}` }) } }
    }
  };
}
