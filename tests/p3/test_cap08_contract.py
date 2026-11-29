import json
import os
import subprocess
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
C8 = os.path.join(ROOT, "p3_gazebo_gt", "capture08")
RUN = os.path.join(ROOT, "outputs", "cap08_static_capture_20261124T031655Z")


class Cap08Tests(unittest.TestCase):
    def test_runtime_oracle_present(self):
        o = json.load(open(os.path.join(C8, "runtime_oracle.json")))
        self.assertEqual(len(o["models"]), 25)
        self.assertEqual(len(o["ray_probes"]), 47)
        self.assertTrue(any(x["model"] == "station_0" for x in o["ray_probes"]))

    def test_static_guard_and_run(self):
        s = json.load(open(os.path.join(C8, "stations_confirmed_static.json")))
        self.assertEqual(s["plan_status"], "CONFIRMED_STATIC")
        self.assertEqual(len(s["scenes"]), 2)
        self.assertEqual([x["sensor_pose"] for x in s["scenes"]],
                         [[-4.0, 4.0, 2.0, 0.0], [0.0, 4.0, 2.0, 0.0]])
        p = subprocess.run([sys.executable, os.path.join(ROOT, "p3_gazebo_gt", "cap08_guard.py")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        summary = json.load(open(os.path.join(RUN, "summary.json")))
        self.assertEqual(summary["status"], "COMPLETE")
        self.assertEqual([x["points"] for x in summary["scenes"]], [11168, 9569])
        self.assertTrue(all(x["readback"] == "PASS" for x in summary["scenes"]))

    def test_accumulated_new_run(self):
        a = json.load(open(os.path.join(RUN, "accumulated", "accumulated_manifest.json")))
        self.assertEqual(a["total_points"], 20737)
        self.assertEqual(a["class_counts"]["0"], 0)


if __name__ == "__main__":
    unittest.main()
