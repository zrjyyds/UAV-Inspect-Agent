import json
import os
import unittest

import numpy as np


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUN = os.path.join(ROOT, "outputs", "cap04_capture_20261123T132321Z")
CAT = os.path.join(ROOT, "p3_gazebo_gt", "capture04", "world_catalog.json")


class Cap04Tests(unittest.TestCase):
    def test_world_catalog_and_five_classes(self):
        c = json.load(open(CAT))
        self.assertEqual(len(c["objects"]), 25)
        classes = {o["semantic_id"] for o in c["objects"]}
        self.assertEqual(classes, {1, 2, 3, 4, 5})
        self.assertEqual(sum(1 for o in c["objects"] if o["semantic_id"] == 3), 12)
        self.assertEqual(sum(1 for o in c["objects"] if o["semantic_id"] == 4), 5)
        self.assertEqual(sum(1 for o in c["objects"] if o["semantic_id"] == 5), 6)
        self.assertNotIn("13", [o["instance_name"] for o in c["objects"]])
        self.assertNotIn("14", [o["instance_name"] for o in c["objects"]])

    def test_three_station_capture_and_accumulation(self):
        s = json.load(open(os.path.join(RUN, "summary.json")))
        self.assertEqual(s["status"], "COMPLETE")
        self.assertEqual([x["frames"] for x in s["scenes"]], [2, 2, 2])
        self.assertTrue(all(x["readback"] == "PASS" for x in s["scenes"]))
        a = json.load(open(os.path.join(RUN, "accumulated", "accumulated_manifest.json")))
        self.assertEqual(a["total_points"], 71968)
        self.assertEqual(a["class_counts"], {"0": 0, "1": 44650, "2": 10738,
                                             "3": 13632, "4": 2592, "5": 356})
        z = np.load(os.path.join(RUN, "accumulated", "accumulated_world_cloud.npz"), allow_pickle=True)
        self.assertEqual(len(z["points"]), 71968)
        self.assertEqual(set(z["station"].tolist()), {"random10_s0", "random10_s1", "random10_s2"})
        cov = json.load(open(os.path.join(RUN, "accumulated", "coverage.json")))
        self.assertEqual([x["new_voxels"] for x in cov["order"]], [1402, 540, 367])

    def test_frame_identity_and_pose(self):
        st = json.load(open(os.path.join(ROOT, "p3_gazebo_gt", "capture04", "stations.json")))
        self.assertEqual(len(st["scenes"]), 3)
        poses = [x["sensor_pose"] for x in st["scenes"]]
        self.assertEqual(len({tuple(x) for x in poses}), 3)
        self.assertEqual(poses[0], [0.0, 0.0, 1.5, 0.0])
        for x in st["scenes"]:
            self.assertTrue(os.path.exists(x["world"]))
            self.assertTrue(os.path.exists(os.path.join(RUN, x["scene_id"], "readback.json")))


if __name__ == "__main__":
    unittest.main()

