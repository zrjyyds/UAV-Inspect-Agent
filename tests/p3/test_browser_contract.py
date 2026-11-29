import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CATALOG = os.path.join(ROOT, "p3_gazebo_gt", "industrial_catalog.json")
PAGE = os.path.join(ROOT, "p3_web", "index.html")


class BrowserContractTests(unittest.TestCase):
    def test_catalog_has_only_two_selectable_worlds(self):
        c = json.load(open(CATALOG))
        self.assertEqual(c["max_scenes"], 2)
        self.assertEqual(len(c["scenes"]), 2)
        self.assertEqual([s["scene_id"] for s in c["scenes"]], ["sceneA", "sceneB"])
        self.assertTrue(all(s["selectable"] for s in c["scenes"]))
        self.assertTrue(c["scenes"][0]["annotated"])
        self.assertFalse(c["scenes"][1]["annotated"])

    def test_page_draw_loop_and_selection_contract(self):
        s = open(PAGE).read()
        self.assertIn("requestAnimationFrame(draw);", s)
        self.assertIn("function draw(){", s)
        self.assertIn("__p3debug", s)
        self.assertIn("/api/scenes", s)
        self.assertIn("scene_ids", s)
        self.assertIn("renderFrame", s)
        self.assertIn("RENDER_ERROR", s)


if __name__ == "__main__":
    unittest.main()

