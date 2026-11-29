import json
import os
import unittest

from p3_semantic.geometry_check import check_capture


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCAN_ROOT = os.path.join(ROOT, "outputs", "p3_multiscene_final_20261123T073628Z")
DS = os.path.join(ROOT, "outputs", "p3_multiscene_dataset_final_20261123T073929Z")


class MultiSceneTests(unittest.TestCase):
    def test_four_scenes_five_poses_and_scene_split(self):
        scenes = json.load(open(os.path.join(SCAN_ROOT, "scenes.json")))
        self.assertEqual(len({s["scene_id"] for s in scenes}), 4)
        self.assertEqual(len(scenes), 20)
        for sid in {s["scene_id"] for s in scenes}:
            self.assertEqual(sum(1 for s in scenes if s["scene_id"] == sid), 5)
        splits = json.load(open(os.path.join(DS, "splits.json")))
        self.assertEqual(splits["split_scenes"]["train"], ["sceneA", "sceneB"])
        self.assertEqual(splits["split_scenes"]["val"], ["sceneC"])
        self.assertEqual(splits["split_scenes"]["test"], ["sceneD"])
        self.assertEqual(len(splits["frames"]), 20)
        for split in ("train", "val", "test"):
            frames = [f for f in splits["frames"] if f["split"] == split]
            self.assertTrue(frames)
            self.assertTrue(any(f["class_counts"]["1"] > 0 for f in frames))
            self.assertTrue(any(f["class_counts"]["2"] > 0 for f in frames))
            self.assertTrue(any(f["class_counts"]["3"] > 0 for f in frames))

    def test_independent_geometry_check_all_frames(self):
        scenes = json.load(open(os.path.join(SCAN_ROOT, "scenes.json")))
        checked = mismatches = 0
        for s in scenes:
            base = os.path.basename(s["world"]).replace(".world", "")
            cap = os.path.join(SCAN_ROOT, "frames", base, "capture")
            r = check_capture(cap, s)
            checked += r["checked"]
            mismatches += r["mismatches"]
        self.assertGreater(checked, 5000)
        self.assertEqual(mismatches, 0)

    def test_dataset_counts(self):
        import numpy as np
        total = 0
        classes = {1: 0, 2: 0, 3: 0}
        for name in os.listdir(os.path.join(DS, "samples")):
            z = np.load(os.path.join(DS, "samples", name, "points.npz"))
            total += len(z["points"])
            for c in classes:
                classes[c] += int((z["semantic_id"] == c).sum())
        self.assertEqual(total, 42021 + 15748 + 2218)
        self.assertEqual(classes, {1: 42021, 2: 15748, 3: 2218})


if __name__ == "__main__":
    unittest.main()
