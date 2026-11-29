import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SUMMARY = os.path.join(ROOT, "outputs", "p3_train_candidates2_20261123T075754Z", "summary.json")


class CandidateTests(unittest.TestCase):
    def test_three_candidates_three_seeds_and_equipment(self):
        r = json.load(open(SUMMARY))
        self.assertEqual(len(r["candidates"]), 9)
        self.assertEqual({x["candidate"] for x in r["candidates"]},
                         {"weighted_xyz", "balanced_xyz", "weighted_xyz_r"})
        seeds = {(x["candidate"], x["seed"]) for x in r["candidates"]}
        self.assertEqual(len(seeds), 9)
        self.assertGreater(r["selected_val"]["equipment_recall"], 0.0)
        self.assertGreater(r["selected_test"]["equipment_recall"], 0.0)
        self.assertTrue(r["selected_test"]["already_exposed"])
        self.assertIn("sceneD", r["note"])


if __name__ == "__main__":
    unittest.main()
