import importlib.util
import os
import unittest

ROOT = "/opt/uav-inspect-agent"


def load():
    spec = importlib.util.spec_from_file_location(
        "motion_verify", os.path.join(ROOT, "tools/motion_verify.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_grounded_and_disarmed_is_landed(self):
        self.assertEqual(self.v.classify_state(0.02, True, False), "landed")

    def test_high_and_flying_is_airborne(self):
        self.assertEqual(self.v.classify_state(0.5, False, True), "airborne")

    def test_armed_low_but_not_landed_is_unknown(self):
        self.assertEqual(self.v.classify_state(0.05, False, True), "unknown")

    def test_missing_height_is_unknown(self):
        self.assertEqual(self.v.classify_state(None, False, True), "unknown")

    def test_recovery_action_mapping(self):
        self.assertEqual(self.v.recovery_action("landed"), "disarm")
        self.assertEqual(self.v.recovery_action("airborne"), "land_then_disarm")
        self.assertEqual(self.v.recovery_action("unknown"), "land_then_disarm")


class RecoveryOkTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_still_armed_blocks_next_cycle(self):
        self.assertFalse(self.v.recovery_ok(armed=True, landed_flag=True, z_rel=0.0))

    def test_airborne_blocks_next_cycle(self):
        self.assertFalse(self.v.recovery_ok(armed=False, landed_flag=False, z_rel=0.5))

    def test_grounded_disarmed_allows_cycle(self):
        self.assertTrue(self.v.recovery_ok(armed=False, landed_flag=True, z_rel=0.02))

    def test_unknown_height_blocks(self):
        self.assertFalse(self.v.recovery_ok(armed=False, landed_flag=True, z_rel=None))


class TakeoffTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_low_relative_height_fails(self):
        self.assertFalse(self.v.takeoff_ok(z_rel=0.10, armed=True, mode="OFFBOARD"))

    def test_sufficient_height_passes(self):
        self.assertTrue(self.v.takeoff_ok(z_rel=0.40, armed=True, mode="OFFBOARD"))

    def test_disarmed_fails(self):
        self.assertFalse(self.v.takeoff_ok(z_rel=0.5, armed=False, mode="OFFBOARD"))


class HoverTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_short_duration_fails(self):
        s = [(i * 0.1, 0.5, 0.05) for i in range(10)]
        self.assertFalse(self.v.hover_ok(s, min_duration_s=3.0))

    def test_dip_fails(self):
        s = [(i * 0.1, 0.5 if i < 30 else 0.1, 0.05) for i in range(40)]
        self.assertFalse(self.v.hover_ok(s))

    def test_long_stable_passes(self):
        s = [(i * 0.1, 0.5, 0.05) for i in range(40)]
        self.assertTrue(self.v.hover_ok(s))


class WaypointTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_low_altitude_at_waypoint_fails(self):
        self.assertFalse(self.v.waypoint_ok(0.3, 0.0, 0.05, 0.3, 0.0))

    def test_far_fails(self):
        self.assertFalse(self.v.waypoint_ok(0.0, 0.0, 0.5, 0.3, 0.0))

    def test_reached_at_height_passes(self):
        self.assertTrue(self.v.waypoint_ok(0.29, 0.02, 0.5, 0.3, 0.0))


class LandingTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_armed_not_landed(self):
        self.assertFalse(self.v.landed_ok(0.02, True, True))

    def test_no_ground_contact_fails(self):
        self.assertFalse(self.v.landed_ok(0.02, False, False))

    def test_grounded_disarmed_passes(self):
        self.assertTrue(self.v.landed_ok(0.02, True, False))


class EnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.v = load()

    def test_radius_over_limit_fails(self):
        self.assertFalse(self.v.envelope_ok(0.6, 0.0, 0.5))

    def test_inside_passes(self):
        self.assertTrue(self.v.envelope_ok(0.2, 0.1, 0.5))


if __name__ == "__main__":
    unittest.main()
