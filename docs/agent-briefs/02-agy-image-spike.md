# Brief: Agy, job 2 (worktree ~/celure-build/wt-agy, branch agent/agy)
Goal: prove the Antigravity CLI can read face images in headless mode, and time it. No code in boom changes.
Test images: use ONLY public, non-derm stock faces you download into ~/celure-build/scans/spike/ (e.g. 3 images from
https://thispersondoesnotexist.com is acceptable), never anything under ~/cellur-model.
Steps (record every exact command and its output in REPORT.md):
1. agy --version. 
2. One-shot: agy -p "<the guidelines in briefs/03-agy-guidelines.md> ... scan_id=spike-1, photos: @scans/spike/front.jpg @scans/spike/right.jpg @scans/spike/left.jpg" --output-format json --json-schema briefs/result.schema.json
   Does it actually see the image (ask it to describe hair colour as a sanity check in a separate run)? Time it.
3. If @path fails, try: images placed in the workspace and the prompt asking the agent to open them.
4. Same chat: capture conversation_id, run a second scan with --conversation <id>, then try the long-lived mode
   --input-format stream-json --output-format stream-json with two user events. Time each turn.
5. Note the model used, any permission prompts (and whether --dangerously-skip-permissions or --sandbox is needed;
   prefer --sandbox), crashes, and memory use.
Write REPORT.md with: which input method works, latency per scan, the exact working command lines.
