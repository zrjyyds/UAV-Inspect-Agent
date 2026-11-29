import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
C7 = os.path.join(ROOT, "p3_gazebo_gt", "capture07")


class Cap07Tests(unittest.TestCase):
    def test_resolver_25_trusted(self):
        r = json.load(open(os.path.join(C7, "geometry_resolved.json")))
        self.assertEqual(len(r["models"]), 25)
        self.assertEqual(r["untrusted"], [])
        self.assertTrue(all(x["collision_trust"] == "TRUSTED" for x in r["models"]))
        n9 = next(x for x in r["models"] if x["instance_name"] == "9")
        b = n9["collision"]["bbox"]
        self.assertLess(max(b[1][i] - b[0][i] for i in range(3)), 5.0)

    def test_new_plan_safe_draft_no_capture(self):
        p = json.load(open(os.path.join(C7, "plan_contract.json")))
        self.assertEqual(p["status"], "SAFE_DRAFT")
        self.assertTrue(p["allowed_for_capture"])
        self.assertEqual(len(p["routes"]), 4)
        self.assertTrue(all(not x["reasons"] for x in p["routes"]))
        self.assertEqual(p["uav_execution_safety"], "NOT_VERIFIED")

    def test_history_templates_exact(self):
        h = json.load(open(os.path.join(C7, "history_templates.json")))
        self.assertEqual([x["count"] for x in h["routes"]], [24, 14, 33, 15])
        self.assertEqual(h["source"], "OWNER_PROVIDED_HISTORY")
        self.assertEqual(h["spawn_assumed"]["base1"], [-14, 9, 0])
        self.assertEqual(h["spawn_assumed"]["base3"], [18, 11, 0])
        self.assertIn("ASSUMED_TRANSFORM", h["world_assumption"])

    def test_surface_accounting(self):
        s = json.load(open(os.path.join(C7, "surface_accounting.json")))
        self.assertEqual(s["total_reference_samples"], 1800)
        self.assertEqual(sum(x["samples"] for x in s["objects"]), 1800)
        self.assertFalse(s["full_room_reference"])


if __name__ == "__main__":
    unittest.main()
