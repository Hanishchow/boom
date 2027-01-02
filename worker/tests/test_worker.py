import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER = os.path.dirname(HERE)
sys.path.insert(0, WORKER)

import celure_worker  # noqa: E402
import mock_base44  # noqa: E402
from agy_session import AgySession  # noqa: E402
from result_schema import extract_json, validate  # noqa: E402

SECRET = "test-secret"
# A 1x1 JPEG is enough: the fake reader only checks the file exists.
JPEG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbd3ffd9")


class WorkerEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.photos = os.path.join(self.tmp, "photos")
        os.makedirs(self.photos)
        for n in ("front.jpg", "right.jpg", "left.jpg"):
            with open(os.path.join(self.photos, n), "wb") as f:
                f.write(JPEG)
        self.srv, self.state = mock_base44.serve(self.photos, 0, SECRET)
        self.state.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.log = os.path.join(self.tmp, "agy.log")
        self.env = {
            "CELURE_FUNCTIONS_URL": "http://127.0.0.1:%d/functions/{name}" % self.state.port,
            "CELURE_WORKER_SECRET": SECRET,
            "AGY_BIN": json.dumps([sys.executable, os.path.join(HERE, "fake_agy.py")]),
            "CELURE_AGY_WORKDIR": os.path.join(self.tmp, "ws"),
            "CELURE_POLL_SECONDS": "0.05",
            "CELURE_TURN_TIMEOUT": "5",
            "FAKE_AGY_LOG": self.log,
        }

    def tearDown(self):
        self.srv.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def queue(self, n=1, files=("front.jpg", "right.jpg", "left.jpg")):
        for _ in range(n):
            self.state.jobs.append({"scan_id": "scan-%d" % len(self.state.jobs), "status": "queued", "attempts": 0,
                                    "file_uris": dict(zip(("front", "right", "left"), files)),
                                    "context": {"skin_concerns": ["acne"]}})

    def run_worker(self, max_scans, extra_env=None):
        env = dict(self.env, **(extra_env or {}))
        old = dict(os.environ)
        os.environ.update(env)
        try:
            celure_worker.main(["--max-scans", str(max_scans)])
        finally:
            os.environ.clear()
            os.environ.update(old)

    def scans_dir_empty(self):
        d = os.path.join(self.env["CELURE_AGY_WORKDIR"], "scans")
        return not os.path.exists(d) or os.listdir(d) == []

    def test_three_scans_in_one_stream_chat(self):
        self.queue(3)
        self.run_worker(3)
        self.assertEqual([j["status"] for j in self.state.jobs], ["done"] * 3)
        convs = {j["reader_meta"]["conversation_id"] for j in self.state.jobs}
        self.assertEqual(len(convs), 1, "all scans share one chat")
        self.assertEqual(open(self.log).read().count("stream start"), 1, "one agy process for all scans")
        self.assertTrue(self.scans_dir_empty(), "photos deleted after each scan")

    def test_oneshot_mode_keeps_one_conversation(self):
        self.queue(2)
        self.run_worker(2, {"AGY_MODE": "oneshot"})
        self.assertEqual([j["status"] for j in self.state.jobs], ["done", "done"])
        self.assertEqual(len({j["reader_meta"]["conversation_id"] for j in self.state.jobs}), 1)

    def test_fresh_mode_gives_every_scan_its_own_chat(self):
        self.queue(2)
        self.run_worker(2, {"AGY_MODE": "fresh"})
        self.assertEqual([j["status"] for j in self.state.jobs], ["done", "done"])
        self.assertEqual(len({j["reader_meta"]["conversation_id"] for j in self.state.jobs}), 2)

    def test_invalid_answer_gets_one_correction(self):
        self.queue(1)
        self.run_worker(1, {"FAKE_AGY": "bad_then_good"})
        self.assertEqual(self.state.jobs[0]["status"], "done")

    def test_process_that_dies_between_scans_is_resumed_in_the_same_chat(self):
        self.queue(2)
        self.run_worker(2, {"FAKE_AGY": "crash_after_first"})
        self.assertEqual([j["status"] for j in self.state.jobs], ["done", "done"])
        log = open(self.log).read()
        self.assertIn("crash", log)
        self.assertIn("--conversation", log)
        self.assertEqual(len({j["reader_meta"]["conversation_id"] for j in self.state.jobs}), 1)

    def test_after_a_timeout_the_next_scan_starts_a_fresh_chat(self):
        self.queue(1)
        self.run_worker(1, {"FAKE_AGY": "slow", "CELURE_TURN_TIMEOUT": "1"})
        self.queue(1)
        self.run_worker(1)
        self.assertEqual(self.state.jobs[1]["status"], "done")
        self.assertEqual(self.state.jobs[1]["result"]["scan_id"], self.state.jobs[1]["scan_id"])

    def test_windows_style_paths_with_spaces(self):
        from agy_session import _split
        self.assertEqual(_split('"C:\\Program Files\\agy\\agy.exe"', single_path=True), ["C:\\Program Files\\agy\\agy.exe"])
        self.assertEqual(_split('["a b.exe", "--x"]'), ["a b.exe", "--x"])

    def test_timeout_fails_the_scan_and_cleans_up(self):
        self.queue(1)
        self.run_worker(1, {"FAKE_AGY": "slow", "CELURE_TURN_TIMEOUT": "1"})
        self.assertEqual(self.state.jobs[0]["status"], "failed")
        self.assertIn("timed out", self.state.jobs[0]["error"])
        self.assertTrue(self.scans_dir_empty())

    def test_rotation_starts_a_new_chat(self):
        self.queue(3)
        self.run_worker(3, {"CELURE_ROTATE_AFTER": "2"})
        convs = [j["reader_meta"]["conversation_id"] for j in self.state.jobs]
        self.assertEqual(convs[0], convs[1])
        self.assertNotEqual(convs[1], convs[2])

    def test_missing_photo_fails_cleanly(self):
        self.queue(1, files=("nope.jpg",))
        self.run_worker(1)
        self.assertEqual(self.state.jobs[0]["status"], "failed")

    def test_bad_signature_is_refused(self):
        req = urllib.request.Request("http://127.0.0.1:%d/functions/scan-claim" % self.state.port, data=b"{}",
                                     method="POST", headers={"X-Celure-Timestamp": str(int(time.time() * 1000)),
                                                             "X-Celure-Signature": "00"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        self.assertEqual(e.exception.code, 403)


class Parsing(unittest.TestCase):
    def test_extract_json_from_chatter_and_fences(self):
        self.assertEqual(extract_json('ok ```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json('Here: {"a": {"b": "}"}} thanks'), {"a": {"b": "}"}})

    def test_validate(self):
        self.assertIn("scan_id", validate({"scan_id": "x"}, "y"))


if __name__ == "__main__":
    unittest.main()
