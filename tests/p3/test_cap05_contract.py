import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLAN = os.path.join(ROOT, "p3_gazebo_gt", "capture05", "plan.json")
MESH = os.path.join(ROOT, "p3_gazebo_gt", "capture05", "world_mesh.json")
RUN = os.path.join(ROOT, "outputs", "cap05_planner_capture_20261123T135235Z")


class Cap05Tests(unittest.TestCase):
    def test_planner_generated_stations_and_paths(self):
        p = json.load(open(PLAN))
        self.assertEqual(p["source"], "GENERATED_BY_PLANNER")
        self.assertEqual(p["candidate_count"], 178)
        self.assertEqual(p["selected_count"], 4)
        self.assertEqual([x["pose"][:3] for x in p["selected"]],
                         [[-10.0, 0.0, 1.3], [-10.0, 4.0, 1.3],
                          [-10.0, 8.0, 1.3], [2.0, 0.0, 1.3]])
        for x in p["selected"]:
            self.assertTrue(x["reachable"])
            self.assertGreater(len(x["path"]), 5)

    def test_real_mesh_export(self):
        m = json.load(open(MESH))
        self.assertEqual(len(m["objects"]), 3)
        self.assertEqual({x["instance_name"] for x in m["objects"]},
                         {"1", "table_1", "cabinet_1"})
        self.assertTrue(all(x["triangle_count"] > 1000 for x in m["objects"]))

    def test_planner_driven_capture(self):
        s = json.load(open(os.path.join(RUN, "summary.json")))
        self.assertEqual(s["status"], "COMPLETE")
        self.assertEqual([x["scene_id"] for x in s["scenes"]], ["cap05_s0", "cap05_s1"])
        self.assertTrue(all(x["readback"] == "PASS" for x in s["scenes"]))
        self.assertGreater(sum(x["points"] for x in s["scenes"]), 25000)


if __name__ == "__main__":
    unittest.main()

