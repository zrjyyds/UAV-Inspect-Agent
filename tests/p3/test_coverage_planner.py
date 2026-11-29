import importlib.util
import os
import unittest

ROOT = "/opt/uav-inspect-agent"


def load():
    spec = importlib.util.spec_from_file_location(
        "cp", os.path.join(ROOT, "tools/coverage_planner.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class CoveragePlannerTests(unittest.TestCase):
    def test_surface_reference_nonempty(self):
        cp = load()
        ref = cp.build_surface_reference()
        self.assertGreater(len(ref), 1000)

    def test_ray_aabb_occlusion(self):
        cp = load()
        import numpy as np
        lo = np.array([0., 0., 0.]); hi = np.array([1., 1., 1.])
        self.assertTrue(cp.ray_aabb(np.array([0.5, -2, 0.5]), np.array([0, 1, 0]), lo, hi))
        self.assertFalse(cp.ray_aabb(np.array([0.5, -2, 0.5]), np.array([1, 0, 0]), lo, hi))

    def test_triangle_grid_vs_brute(self):
        cp = load()
        import numpy as np
        tris = np.array([
            [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
            [[0, 0, 2], [1, 0, 2], [0, 1, 2]],
        ], float)
        grid = cp.TriangleGrid(tris, cell=0.5, lo=np.array([-2, -2, -2]), hi=np.array([2, 2, 4]))
        rays = [ (np.array([0.2, 0.2, -1]), np.array([0, 0, 1])),
                 (np.array([0.2, 0.2, 3]), np.array([0, 0, -1])) ]
        for org, d in rays:
            gh = grid.query(org, d)
            bh = None; bt = np.inf
            for i, t in enumerate(tris):
                hit = cp.ray_tri(org, d, t[0], t[1], t[2])
                if hit is not None and hit < bt:
                    bt = hit; bh = i
            self.assertEqual(gh, bh)

    def test_visibility_cache_invalidation_and_resume(self):
        cp = load()
        import tempfile, numpy as np
        p = os.path.join(tempfile.mkdtemp(), "vcache.json")
        c = cp.VisibilityCache(p, "k1")
        c.data.setdefault("candidates", {})["a"] = [0, 1]
        c.save()
        c2 = cp.VisibilityCache(p, "k1")
        self.assertEqual(c2.data["candidates"]["a"], [0, 1])
        with self.assertRaises(RuntimeError):
            cp.VisibilityCache(p, "k2")

    def test_ray_tri_occlusion(self):
        cp = load()
        import numpy as np
        a = np.array([0., 0., 0.]); b = np.array([1., 0., 0.]); c = np.array([0., 1., 0.])
        # front surface at z=0, ray hits it
        self.assertIsNotNone(cp.ray_tri(np.array([0.2, 0.2, 2.]), np.array([0, 0, -1]), a, b, c))
        # parallel ray misses
        self.assertIsNone(cp.ray_tri(np.array([0.2, 0.2, 2.]), np.array([1, 0, 0]), a, b, c))


if __name__ == "__main__":
    unittest.main()
