# Brief: OpenCode, job 4 (worktree ~/celure-build/wt-opencode, branch agent/opencode)
Read 00-contract.md and 03-agy-guidelines.md. WAIT to start until ~/celure-build/wt-agy/REPORT.md exists; use the
input method and command lines it found to work.
Build worker/ in this worktree (Python 3, stdlib + httpx + jsonschema only, venv in worker/.venv):
- celure_worker.py: loop: POST scan-claim (HMAC header) every 2 s; on a job download the signed images into
  ~/celure-build/scans/<scan_id>/ ; send one turn into the Agy session; parse and validate against
  briefs/result.schema.json; on invalid, send one correction turn showing the validation error; POST scan-result;
  ALWAYS delete the scan folder afterwards (finally block). 60 s timeout per scan -> ok:false.
- agy_session.py: owns ONE long-lived `agy` process (stream-json in/out). First turn = 03-agy-guidelines.md
  + casebook.md; expects {"ready": true}. Rotates (new process, new conversation) after 50 scans or 24 h.
  If the process dies, resume with --conversation <id> once, else start a fresh chat. Logs conversation_id.
- shadow.py: stub hook shadow_predict(image_paths) -> None, called after Agy, logs to worker/shadow.log.
  Later it will call ~/cellur-model/model (DINOv2-base heads). Do not import torch now.
- casebook.md: empty template with headings "Corrected examples" and "Common mistakes".
- celure-agy-worker.service: systemd --user unit, EnvironmentFile=%h/.config/celure-worker.env
  (BASE44_FUNCTIONS_URL, CELURE_WORKER_SECRET, WORKER_ID). Do not create the env file or enable the unit.
- tests/: a fake Base44 server (http.server) and a fake agy script that echoes a valid result, and an end-to-end
  test of claim -> agy -> result -> cleanup, plus timeout, invalid-JSON retry, and process-crash resume.
Never log image bytes, names or emails. Write REPORT.md. Commit on agent/opencode, do not push.
