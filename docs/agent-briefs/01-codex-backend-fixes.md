# Brief: Codex, job 1 (worktree ~/celure-build/wt-codex, branch agent/codex)
Read 00-contract.md first.
Fix in base44/functions:
1. analyze-skin/entry.js: define GLOBAL_DAILY_CAP from env (Deno.env.get('GLOBAL_DAILY_CAP'), default 500).
   The per-user count must filter by created_by = user.email (it currently counts everything the RLS returns; verify).
   Replace model 'claude-sonnet-4-20250514' with a constant CLAUDE_MODEL read from env, default 'claude-sonnet-5-5'.
   CORS: also allow origins listed in env ALLOWED_ORIGINS (comma-separated) and any https://*.vercel.app is NOT
   allowed by default; only the listed ones.
   Return {error} JSON on 500 without leaking error.message to the client.
2. save-scan/entry.js: spread client fields FIRST and set profile_id LAST in all three creates, and drop
   client-supplied id/created_by/profile_id keys.
3. Add base44/functions/_tests/ (or a scripts/ folder) with a Deno test that runs both handlers against a stubbed
   base44 client and a stubbed fetch, covering: cap defined, model constant used, CORS allow/deny, profile_id override blocked.
Run: deno test (install deno to ~/.deno only if missing, via the official script). Do not run npm install.
Write REPORT.md. Do not commit secrets. Commit on agent/codex, do not push.
