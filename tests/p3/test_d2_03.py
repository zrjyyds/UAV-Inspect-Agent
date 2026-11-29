import os
import sys
import unittest

ROOT = "/opt/uav-inspect-agent"
sys.path.insert(0, ROOT)

from d2_03.motion_interface import SimMotionAdapter
from d2_03.waypoint_executor import WaypointTask, SimClock, DualClock
from d2_03.coverage import GridCoverage, footprint_points
from d2_03.map_manager import MapManager


WPS = [{"x": 1.0, "y": 0.0, "z": 1.0, "yaw": 0.0},
       {"x": 1.0, "y": 1.0, "z": 1.0, "yaw": 0.0}]


class SimAdapterTests(unittest.TestCase):
    def test_reaches_target(self):
        m = SimMotionAdapter(start=(0, 0, 1, 0), speed=1.0, tol=0.1)
        m.connect()
        m.command(WPS[0])
        c = SimClock()
        for _ in range(100):
            m.step(0.1)
            c.advance(0.1)
        self.assertTrue(m.feedback()["reached"])

    def test_unconnected_raises(self):
        m = SimMotionAdapter()
        with self.assertRaises(RuntimeError):
            m.command(WPS[0])


class ExecutorTests(unittest.TestCase):
    def test_all_reached(self):
        m = SimMotionAdapter(start=(0, 0, 1, 0), speed=1.0, tol=0.1)
        t = WaypointTask(WPS, tol=0.15, per_wp_timeout_s=60)
        r = t.run(m, SimClock(), dt=0.1)
        self.assertEqual(r["reached"], 2)
        self.assertFalse(r["aborted"])

    def test_timeout_marks_failed_then_skipped(self):
        m = SimMotionAdapter(start=(0, 0, 1, 0), speed=0.001, tol=0.1)
        t = WaypointTask(WPS, tol=0.15, per_wp_timeout_s=1.0)
        r = t.run(m, SimClock(), dt=0.1)
        self.assertGreaterEqual(r["skipped"] + r["failed"], 1)
        self.assertLess(r["reached"], 2)

    def test_abort_stops(self):
        m = SimMotionAdapter(start=(0, 0, 1, 0), speed=0.5, tol=0.1)
        t = WaypointTask(WPS)
        t.abort("operator")
        r = t.run(m, SimClock(), dt=0.1)
        self.assertTrue(r["aborted"])
        self.assertEqual(r["reached"], 0)

    def test_pause_blocks_progress(self):
        m = SimMotionAdapter(start=(0, 0, 1, 0), speed=1.0, tol=0.1)
        t = WaypointTask(WPS, per_wp_timeout_s=1.0)
        t.pause()
        r = t.run(m, SimClock(), dt=0.1, max_steps=10)
        self.assertEqual(r["reached"], 0)


class DualClockTests(unittest.TestCase):
    def test_backwards_detected(self):
        vals = iter([0.0, 0.0, -1.0])
        dc = DualClock(sim_now=lambda: next(vals))
        dc.sim(); dc.sim(); dc.sim()
        self.assertTrue(dc.sim_backwards)

    def test_stall_detected(self):
        dc = DualClock(sim_now=lambda: 5.0)
        dc.sim(); dc.sim()
        self.assertTrue(dc.sim_stalled)

    def test_normal_not_flagged(self):
        vals = iter([0.0, 0.1, 0.2, 0.3])
        dc = DualClock(sim_now=lambda: next(vals))
        for _ in range(4):
            dc.sim()
        self.assertFalse(dc.sim_backwards)

    def test_rtf_computation(self):
        import time
        t0 = time.monotonic()
        dc = DualClock(sim_now=lambda: (time.monotonic() - t0) * 0.5,
                       wall_now=time.monotonic)
        dc.sim()
        self.assertAlmostEqual(dc.rtf(window_s=0.05), 0.5, places=1)


class CoverageTests(unittest.TestCase):
    def test_footprint_grows_cells(self):
        c = GridCoverage(cell=1.0)
        c.observe(footprint_points(0, 0, 1, radius=2.0))
        first = len(c.cells)
        c.observe(footprint_points(5, 5, 1, radius=2.0))
        self.assertGreater(len(c.cells), first)

    def test_ratio_bounded(self):
        c = GridCoverage(cell=1.0)
        c.observe(footprint_points(0, 0, 1))
        rep = c.report()
        self.assertLessEqual(rep["coverage_ratio"], 1.0)


class MapTests(unittest.TestCase):
    def test_missing_pcd_raises(self):
        m = MapManager("/nonexistent/x.pcd")
        with self.assertRaises(Exception):
            m.load()


if __name__ == "__main__":
    unittest.main()
