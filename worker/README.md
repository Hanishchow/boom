# Celure Agy scan worker

Pulls queued selfie scans from Base44, has the Antigravity CLI (`agy`) read the photos in
one long-lived chat with the fixed Celure guidelines, validates the JSON and posts it back.
Plan: https://claude.ai/artifact/GuBLkS2i7BMGq8rhvsUqEg. Contract: `docs/agent-briefs/00-contract.md`.

```
Browser --submit-scan--> Base44 ScanJob (queued)
worker  --scan-claim-->  job + 5-min signed photo URLs
worker  -> downloads photos to agy-workspace/scans/<scan_id>/ -> one turn in the Agy chat
worker  -> validates the answer (one correction turn if invalid) --scan-result--> ScanJob done
worker  -> deletes the photos
Browser --scan-status--> result (or falls back to analyze-skin + triage-severity)
```

Files
- `celure_worker.py` main loop, Base44 calls (HMAC signed), downloads, cleanup
- `agy_session.py` the one Agy chat: `stream` mode (one process, stream-json stdin) or `oneshot`
  (`agy -p --conversation <id>`), seeding, rotation, crash resume
- `guidelines.md` the reader's instructions. PLACEHOLDER until the R&D and medical teams send theirs:
  replace this file and restart; no code change needed
- `casebook.md` corrected examples fed into every new chat
- `result_schema.py` / `result.schema.json` the answer format
- `shadow.py` slot for the Cellur DINOv2 model (logs only; off until `CELLUR_SHADOW_CMD` is set)
- `mock_base44.py` local stand-in for the Base44 functions, for tests before deploying
- `tests/` unit and end-to-end tests with a fake agy: `python -m unittest discover -s tests`

## Local end-to-end test (PC or server)

```
set CELURE_WORKER_SECRET=local-test          (PowerShell: $env:CELURE_WORKER_SECRET="local-test")
python mock_base44.py --photos C:\path\to\test-faces              # terminal 1
set CELURE_FUNCTIONS_URL=http://127.0.0.1:8787/functions/{name}
python celure_worker.py                                            # terminal 2
python mock_base44.py --photos C:\path\to\test-faces --submit front.jpg right.jpg left.jpg   # terminal 3
```
Use stock or synthetic faces only for tests, never real user or derm photos.

## Server (celureai)

```
cp celure-worker.env.example ~/.config/celure-worker.env && chmod 600 ~/.config/celure-worker.env  # fill it in
mkdir -p ~/.config/systemd/user && cp celure-agy-worker.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now celure-agy-worker
journalctl --user -u celure-agy-worker -f
loginctl enable-linger $USER   # keep it running without an open login
```
`agy` must be signed in once on the server (`agy login --no-browser`).

## Base44 secrets the functions need
`CELURE_WORKER_SECRET` (same as the worker), optional `GLOBAL_DAILY_CAP`, `SCAN_QUEUE_TIMEOUT_MS`,
`CLAUDE_MODEL`, `ALLOWED_ORIGINS`. Frontend: `VITE_SCAN_READER=agy` turns the Agy path on.
