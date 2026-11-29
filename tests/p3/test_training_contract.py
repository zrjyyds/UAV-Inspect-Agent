import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPORT = os.path.join(ROOT, "outputs", "p3_train_final_20261123T073938Z", "report.json")


class TrainingContractTests(unittest.TestCase):
    def test_metrics_and_no_leakage(self):
        r = json.load(open(REPORT))
        self.assertEqual(r["features"], ["x", "y", "z"])
        self.assertNotIn("semantic_id", r["features"])
        self.assertNotIn("hit_entity", r["features"])
        self.assertEqual(set(r["train_scenes"]), {"sceneA", "sceneB"})
        self.assertEqual(set(r["val_scenes"]), {"sceneC"})
        self.assertEqual(set(r["test_scenes"]), {"sceneD"})
        self.assertGreater(r["test"]["accuracy"], r["majority_baseline_accuracy"])
        self.assertIn("per_class_iou", r["test"])
        self.assertIn("confusion", r["test"])
        self.assertGreaterEqual(r["test"]["points"], 10000)


if __name__ == "__main__":
    unittest.main()
