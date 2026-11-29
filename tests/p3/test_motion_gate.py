import importlib.util
import os
import unittest

ROOT = "/opt/uav-inspect-agent"


def load():
    spec = importlib.util.spec_from_file_location(
        "motion_preflight", os.path.join(ROOT, "tools/motion_preflight.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MotionGateTests(unittest.TestCase):
    def setUp(self):
        self.g = load().evaluate_preflight

    def test_all_pass(self):
        g = self.g(connected=True, armed=False, mode="AUTO.LOITER", pose_z=0.5, msg_age_s=0.1)
        self.assertTrue(all(g.values()), g)

    def test_not_connected_fails(self):
        g = self.g(connected=False, armed=False, mode="AUTO.LOITER", pose_z=0.5)
        self.assertFalse(g["connected"])
        self.assertFalse(all(g.values()))

    def test_armed_fails(self):
        g = self.g(connected=True, armed=True, mode="AUTO.LOITER", pose_z=0.5)
        self.assertFalse(g["disarmed"])
        self.assertFalse(all(g.values()))

    def test_unsuitable_mode_fails(self):
        g = self.g(connected=True, armed=False, mode="AUTO.RTL", pose_z=0.5)
        self.assertFalse(g["mode_suitable"])
        self.assertFalse(all(g.values()))

    def test_invalid_pose_fails(self):
        g = self.g(connected=True, armed=False, mode="AUTO.LOITER", pose_z=None)
        self.assertFalse(g["position_estimate"])
        g2 = self.g(connected=True, armed=False, mode="AUTO.LOITER", pose_z=1e9)
        self.assertFalse(g2["position_estimate"])

    def test_stale_message_fails(self):
        g = self.g(connected=True, armed=False, mode="AUTO.LOITER", pose_z=0.5, msg_age_s=5.0)
        self.assertFalse(g["message_fresh"])
        self.assertFalse(all(g.values()))

    def test_none_mode_fails(self):
        g = self.g(connected=True, armed=False, mode=None, pose_z=0.5)
        self.assertFalse(g["mode_suitable"])
        self.assertFalse(all(g.values()))


if __name__ == "__main__":
    unittest.main()
