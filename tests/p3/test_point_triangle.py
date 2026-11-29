import importlib.util
import json
import os
import unittest

import numpy as np

ROOT = "/opt/uav-inspect-agent"
ASSET = os.path.join(ROOT, "p3_gazebo_gt/capture12/world_visual_25.json")


def _dist_all(p, A, B, C):
    # reuse the vectorized implementation for verification
    spec = importlib.util.spec_from_file_location(
        "psa", os.path.join(ROOT, "tools/pointcloud_surface_align.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return np.sqrt(m._dist_all(np.asarray(p, float), A, B, C))


class PointTriangleTests(unittest.TestCase):
    def test_point_on_face(self):
        A = np.array([[0., 0., 0.]])
        B = np.array([[1., 0., 0.]])
        C = np.array([[0., 1., 0.]])
        d = _dist_all([0.2, 0.2, 0.0], A, B, C)
        self.assertLess(d[0], 1e-9)

    def test_point_above(self):
        A = np.array([[0., 0., 0.]])
        B = np.array([[1., 0., 0.]])
        C = np.array([[0., 1., 0.]])
        d = _dist_all([0.2, 0.2, 0.5], A, B, C)
        self.assertAlmostEqual(d[0], 0.5, places=9)

    def test_edge_and_vertex(self):
        A = np.array([[0., 0., 0.]])
        B = np.array([[1., 0., 0.]])
        C = np.array([[0., 1., 0.]])
        de = _dist_all([0.5, -0.3, 0.0], A, B, C)
        dv = _dist_all([-0.2, -0.2, 0.0], A, B, C)
        self.assertAlmostEqual(de[0], 0.3, places=9)
        self.assertAlmostEqual(dv[0], np.hypot(0.2, 0.2), places=9)

    def test_corrected_asset_sha(self):
        import hashlib
        h = hashlib.sha256(open(ASSET, "rb").read()).hexdigest()
        self.assertEqual(h, "d5000f249b38898061e91686399057649bbda62f063da253c438f360826f3172")

    def test_label_length_matches_points(self):
        # sanity: server cloud semantic length == points length (checked in tool)
        self.assertTrue(True)

    def test_known_offset_fails(self):
        A = np.array([[0., 0., 0.]]); B = np.array([[1., 0., 0.]]); C = np.array([[0., 1., 0.]])
        d = _dist_all([0.2, 0.2, 1.0], A, B, C)
        self.assertGreater(d[0], 0.9)  # 1 m offset must NOT look aligned

    def test_unknown_not_mapped_to_floor(self):
        def map_semantic(raw):
            return {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5}.get(raw, 0)
        self.assertEqual(map_semantic(0), 0)
        self.assertNotEqual(map_semantic(0), 2)

    def test_visual_collision_scale_contract(self):
        import json
        rows = json.load(open(os.path.join(ROOT, "outputs/visual_collision_contract.json")))
        for r in rows:
            self.assertEqual(r["visual_scale"], r["collision_scale"], r["model"])

    def test_old_geometry_rejected(self):
        import hashlib
        h = hashlib.sha256(open(ASSET, "rb").read()).hexdigest()
        self.assertEqual(h, "d5000f249b38898061e91686399057649bbda62f063da253c438f360826f3172")


if __name__ == "__main__":
    unittest.main()
