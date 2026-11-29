import json
import os
import unittest

ROOT = "/opt/uav-inspect-agent"


class WorldAssetTests(unittest.TestCase):
    def test_full_visual_resolution(self):
        p = os.path.join(ROOT, "p3_gazebo_gt/capture12/world_visual_25.json")
        d = json.load(open(p))
        self.assertEqual(d["summary"]["visuals"], 29)
        self.assertEqual(d["summary"]["missing"], 0)
        walls = [x for x in d["instances"] if x["instance_name"] == "base1"]
        self.assertEqual(len(walls), 5)
        ground = [x for x in d["instances"] if x["instance_name"] == "ground_plane"]
        self.assertEqual(len(ground), 1)
        self.assertTrue(any(x.get("material", {}).get("name") == "Gazebo/Grey" for x in d["instances"]))

    def test_exporter_has_no_stride_sampling(self):
        p = os.path.join(ROOT, "p3_gazebo_gt/cap12_mesh_export_v2.py")
        src = open(p).read()
        self.assertNotIn("::8", src)
        self.assertIn("findall(\"visual\")", src)

    def test_shared_renderer_module(self):
        p = os.path.join(ROOT, "p3_web/world_common.js")
        src = open(p).read()
        self.assertIn("buildWorldObjects", src)
        self.assertIn("diffuseColor", src)


if __name__ == "__main__":
    unittest.main()
