"""One long-lived Agy chat that reads Celure scans.

Two ways to talk to the Antigravity CLI (agy), picked with AGY_MODE:

  stream  (default) one `agy` process kept open with --input-format stream-json. Every scan
          is a new user turn in the same chat. This is the "active listener".
  oneshot each scan is `agy -p ... --conversation <id>`, so it is still the same chat, but
          a new process per scan. Used as the fallback when the stream process will not stay up.
  fresh   every scan is its own new chat: one `agy -p` call holding the guidelines and the scan.
          No photo ever shares context with another user's. Slower, nothing to rotate.

The chat is seeded with the guidelines and the casebook and rotated after ROTATE_AFTER
scans or ROTATE_HOURS hours, so it never grows without limit and old scans age out.
"""
import json
import logging
import os
import queue
import shlex
import subprocess
import threading
import time

log = logging.getLogger("celure.agy")


class AgyError(RuntimeError):
    pass


def _split(cmd, single_path=False):
    """A JSON array ("[\"C:/Program Files/agy.exe\", \"--x\"]") is taken as-is. Otherwise AGY_BIN is
    one executable path (spaces allowed) and AGY_ARGS is split POSIX-style."""
    if not isinstance(cmd, str):
        return list(cmd)
    cmd = cmd.strip()
    if cmd.startswith("["):
        return [str(x) for x in json.loads(cmd)]
    if single_path:
        return [cmd.strip('"')]
    return shlex.split(cmd)


class AgySession:
    def __init__(self, agy_bin, workdir, seed_text, mode="stream", extra_args="",
                 rotate_after=50, rotate_hours=24.0, turn_timeout=60.0, json_schema_path=None):
        self.agy = _split(agy_bin, single_path=True)
        self.workdir = workdir
        self.seed_text = seed_text
        self.mode = mode
        self.extra = _split(extra_args) if extra_args else []
        self.rotate_after = rotate_after
        self.rotate_seconds = rotate_hours * 3600
        self.turn_timeout = turn_timeout
        self.json_schema_path = json_schema_path
        self.proc = None
        self.events = None
        self.conversation_id = None
        self.turns = 0
        self.started_at = 0.0
        self.version = self._version()

    # ---------- public ----------

    def ask(self, prompt):
        """Send one scan turn; returns (reply_text, structured_or_None)."""
        if self.mode == "fresh":
            self.conversation_id = None
            self.turns = 0
            reply = self._turn_oneshot(self.seed_text + "\n\n---\n\n" + prompt, seed=False)
            self.turns = 1
            return reply
        self._ensure_chat()
        try:
            reply = self._turn(prompt)
        except AgyError:
            # The turn may or may not have landed in the chat, so never resend it there and never
            # leave a half-answered turn in the pipe: drop this chat, the next scan starts a fresh one.
            self._abandon_chat()
            raise
        self.turns += 1
        return reply

    def _abandon_chat(self):
        self._stop()
        self.conversation_id = None
        self.turns = 0

    def correct(self, problem):
        """Ask the reader to fix its last answer (same chat)."""
        msg = ("Your last answer was not valid: %s. Reply again with the corrected JSON object only, "
               "following the schema exactly." % problem)
        try:
            return self._turn(msg)
        except AgyError:
            self._abandon_chat()
            raise

    def meta(self):
        return {"conversation_id": self.conversation_id or "", "turns_in_chat": self.turns,
                "agy_version": self.version}

    def close(self):
        self._stop()

    # ---------- chat lifecycle ----------

    def _rotation_due(self):
        return (self.turns >= self.rotate_after or
                (self.started_at and time.time() - self.started_at > self.rotate_seconds))

    def _ensure_chat(self):
        alive = self.conversation_id and (self.mode != "stream" or (self.proc and self.proc.poll() is None))
        if alive and not self._rotation_due():
            return
        if alive:
            log.info("rotating chat %s after %d scans", self.conversation_id, self.turns)
        elif self.mode == "stream" and self.conversation_id and not self._rotation_due():
            # process died between scans: pick the same chat back up
            self._stop()
            self._start_stream(resume=True)
            return
        self._stop()
        self.conversation_id = None
        self.turns = 0
        self.started_at = time.time()
        if self.mode == "stream":
            self._start_stream(resume=False)
        text, _ = self._turn(self.seed_text, seed=True)
        if '"ready"' not in text:
            log.warning("seed reply did not confirm ready: %.200s", text)
        log.info("new chat %s (mode=%s)", self.conversation_id, self.mode)

    def _start_stream(self, resume):
        # No -p here: in stream mode agy reads every prompt from stdin (a -p prompt would be dropped).
        cmd = self.agy + ["--input-format", "stream-json", "--output-format", "stream-json"] + self.extra
        if resume and self.conversation_id:
            cmd += ["--conversation", self.conversation_id]
        log.info("starting agy stream process%s", " (resume)" if resume else "")
        self.proc = subprocess.Popen(cmd, cwd=self.workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        self.events = queue.Queue()
        threading.Thread(target=self._pump, args=(self.proc, self.events), daemon=True).start()
        threading.Thread(target=self._drain_stderr, args=(self.proc,), daemon=True).start()

    @staticmethod
    def _pump(proc, q):
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                q.put(json.loads(line))
            except ValueError:
                q.put({"event": "noise", "text": line[:500]})
        q.put({"event": "eof"})

    @staticmethod
    def _drain_stderr(proc):
        for line in proc.stderr:
            line = line.strip()
            if line:
                log.info("agy stderr: %.300s", line)

    def _stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        self.proc = None

    # ---------- one turn ----------

    def _turn(self, text, seed=False):
        if self.mode == "stream":
            return self._turn_stream(text)
        return self._turn_oneshot(text, seed)

    def _turn_stream(self, text):
        if not self.proc or self.proc.poll() is not None:
            raise AgyError("agy process is not running")
        event = {"event": "user", "message": {"content": text}}
        try:
            self.proc.stdin.write(json.dumps(event) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            raise AgyError("could not write to agy: %s" % e)
        deadline = time.time() + self.turn_timeout
        chunks = []
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise AgyError("turn timed out after %ss" % self.turn_timeout)
            try:
                ev = self.events.get(timeout=left)
            except queue.Empty:
                raise AgyError("turn timed out after %ss" % self.turn_timeout)
            kind = ev.get("event")
            if kind == "eof":
                raise AgyError("agy process exited")
            if kind == "step_update":
                su = ev.get("step_update") or {}
                self.conversation_id = su.get("conversation_id") or self.conversation_id
                if su.get("step_type") == "agent_response" and su.get("text_delta"):
                    chunks.append(su["text_delta"])
            elif kind == "result":
                res = ev.get("result") or {}
                self.conversation_id = res.get("conversation_id") or self.conversation_id
                if res.get("status") not in (None, "SUCCESS"):
                    raise AgyError("agy error: %s" % (res.get("error") or res.get("status")))
                return (res.get("response") or "".join(chunks)), res.get("structured_output")

    def _turn_oneshot(self, text, seed):
        cmd = self.agy + ["-p", text, "--output-format", "json"] + self.extra
        if self.conversation_id:
            cmd += ["--conversation", self.conversation_id]
        if self.json_schema_path and not seed:
            cmd += ["--json-schema", self.json_schema_path]
        try:
            out = subprocess.run(cmd, cwd=self.workdir, capture_output=True, text=True, encoding="utf-8",
                                 timeout=self.turn_timeout)
        except subprocess.TimeoutExpired:
            raise AgyError("turn timed out after %ss" % self.turn_timeout)
        if out.stderr.strip():
            log.info("agy stderr: %.300s", out.stderr.strip())
        try:
            res = json.loads(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else {}
        except ValueError:
            raise AgyError("agy printed no JSON envelope (exit %s)" % out.returncode)
        if res.get("status") not in (None, "SUCCESS") or out.returncode != 0:
            raise AgyError("agy error: %s" % (res.get("error") or "exit %s" % out.returncode))
        self.conversation_id = res.get("conversation_id") or self.conversation_id
        return res.get("response") or "", res.get("structured_output")

    def _version(self):
        try:
            out = subprocess.run(self.agy + ["--version"], capture_output=True, text=True, timeout=20)
            return (out.stdout or out.stderr).strip().splitlines()[0][:60]
        except Exception:
            return "unknown"
