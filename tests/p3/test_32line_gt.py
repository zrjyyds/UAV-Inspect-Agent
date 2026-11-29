import json
import os
import unittest

from p3_semantic.dataset import load_sample
from p3_semantic.geometry_check import check_capture


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "outputs", "p3_32line_20261123T075812Z")
DS = os.path.join(ROOT, "outputs", "p3_32line_dataset_20261123T075912Z")


class Sensor32Tests(unittest.TestCase):
    def test_two_views_and_geometry(self):
        scenes = json.load(open(os.path.join(SRC, "scenes.json")))
        self.assertEqual(len(scenes), 2)
        for s in scenes:
            base = os.path.basename(s["world"]).replace(".world", "")
            cap = os.path.join(SRC, "frames", base, "capture")
            r = check_capture(cap, s)
            self.assertEqual(r["mismatches"], 0)
            l = json.load(open(os.path.join(cap, "labels.json")))
            self.assertEqual(l["ray_count"], 16384)
            self.assertGreater(len(l["points"]), 8000)
            self.assertEqual(len(l["points"]), l["published_point_count"])

    def test_32line_dataset_classes(self):
        total = 0
        for name in os.listdir(os.path.join(DS, "samples")):
            s = load_sample(os.path.join(DS, "samples", name))
            total += len(s.points)
            self.assertEqual(s.meta["frame_id"], "p3_lidar32")
            self.assertGreater(int((s.semantic_id == 3).sum()), 0)
        self.assertEqual(total, 8854 + 9057)


if __name__ == "__main__":
    unittest.main()
