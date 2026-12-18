import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from triage_rules import decide, enforce


class Rules(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(decide({"comedones": 3, "inflammatory": 2}, [])[0], "mild")
        self.assertEqual(decide({"comedones": 10, "inflammatory": 10}, [], 1)[0], "mild")
        self.assertEqual(decide({"comedones": 10, "inflammatory": 12}, [], 1)[0], "moderate")
        self.assertEqual(decide({"comedones": 2, "inflammatory": 16}, [], 3)[0], "mild")
        self.assertEqual(decide({"comedones": 2, "inflammatory": 17}, [], 3)[0], "moderate")
        self.assertEqual(decide({"comedones": 20, "inflammatory": 40}, [], 3)[0], "severe")

    def test_comedone_heavy_is_not_severe(self):
        self.assertEqual(decide({"comedones": 60, "inflammatory": 8}, [], 3)[0], "moderate")

    def test_scars_with_active_is_moderate_not_severe(self):
        self.assertEqual(decide({"inflammatory": 6, "atrophic_scars": 5}, [], 1)[0], "mild")
        self.assertEqual(decide({"inflammatory": 12, "atrophic_scars": 9}, [], 1)[0], "moderate")

    def test_red_flags(self):
        self.assertEqual(decide({"inflammatory": 2, "nodules": 1}, [])[0], "severe")
        self.assertEqual(decide({}, ["suspicious_lesion"])[0], "severe")
        self.assertEqual(decide({}, ["made_up_flag"])[0], "mild")

    def test_enforce_keeps_reader_tier(self):
        r = enforce({"lesion_counts": {"comedones": 4, "inflammatory": 3}, "triage": {"severity_tier": "severe"}})
        self.assertEqual(r["triage"]["severity_tier"], "mild")
        self.assertEqual(r["triage"]["reader_tier"], "severe")
        self.assertEqual(r["triage"]["lesion_estimate"], 7)


if __name__ == "__main__":
    unittest.main()
