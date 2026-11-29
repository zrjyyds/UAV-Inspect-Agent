import json
import os
import tempfile
import unittest

from p3_semantic.dataset import load_sample
from p3_semantic.labeled_tsfile_ingest import run


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CAP = os.path.join(ROOT, "outputs", "p3_multiscene_final_20261123T073628Z",
                   "frames", "sceneA_p0", "capture")


class LabeledTsFileTests(unittest.TestCase):
    def test_new_bag_tsfile_p3_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            out = run(CAP, d, "test-labeled")
            self.assertEqual(out["readback"]["status"], "PASS")
            self.assertEqual(out["readback"]["total_source"], 2)
            self.assertEqual(out["readback"]["total_mismatch"], 0)
            s = load_sample(out["sample"]["evidence_uri"].replace("/points.npz", ""))
            self.assertEqual(s.meta["label_source"], "GAZEBO_RAY_COLLISION")
            self.assertEqual(s.meta["point_count"], 2958)
            self.assertTrue(os.path.exists(out["bag"]))
            self.assertTrue(os.path.exists(os.path.join(out["tsfile"], "p3_gt_points", "data.tsfile")))


if __name__ == "__main__":
    unittest.main()
