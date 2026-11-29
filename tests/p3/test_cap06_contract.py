import json
import os
import subprocess
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CAP06 = os.path.join(ROOT, "p3_gazebo_gt", "capture06")


class Cap06ContractTests(unittest.TestCase):
    def test_geometry_audit_flags_untrusted(self):
        a = json.load(open(os.path.join(CAP06, "geometry_audit.json")))
        self.assertEqual(len(a["models"]), 25)
        self.assertIn("9", a["untrusted"])
        self.assertIn("base1", a["untrusted"])
        self.assertIn("ground_plane", a["untrusted"])
        self.assertIn("9", a["fallback"])

    def test_confirmed_plan_is_not_executable(self):
        c = json.load(open(os.path.join(CAP06, "plan_contract.json")))
        self.assertEqual(c["status"], "REJECTED")
        self.assertFalse(c["executable_allowed"])
        self.assertTrue(any("GEOMETRY_UNTRUSTED" in e for e in c["errors"]))
        self.assertTrue(any("table_1" in " ".join(x["reasons"]) for x in c["rejected_stations"]))
        # invalid historical point must not be in the executable subset
        ex = {tuple(x["pose"]) for x in c["executable_stations"]}
        self.assertNotIn((-4.171906047984348, -2.6702986921124983, 1.3, 0.0), ex)

    def test_runner_guard_fails_closed(self):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "p3_gazebo_gt", "cap06_guard.py")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 3)
        self.assertIn("REJECT", p.stdout)

    def test_surface_oracle_is_partial(self):
        s = json.load(open(os.path.join(CAP06, "surface_coverage.json")))
        self.assertEqual(s["oracle"], "COVERAGE_ORACLE_PARTIAL")
        self.assertEqual(s["mesh_objects"], 3)
        self.assertEqual(s["reference_surface_samples"], 1800)


if __name__ == "__main__":
    unittest.main()

