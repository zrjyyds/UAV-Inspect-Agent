import json
import math
import os
import unittest

ROOT = "/opt/uav-inspect-agent"
ASSET = os.path.join(ROOT, "p3_gazebo_gt/capture12/world_visual_25_display.json")


def world_bbox(name):
    d = json.load(open(ASSET))
    inst = next(x for x in d["instances"] if x["instance_name"] == name)
    g = d["geometries"][inst["geometry"]]
    sc = inst["scale"]; pose = inst["T_world_model"]
    y = pose[5]; c = math.cos(y); s = math.sin(y)
    lo = [1e9] * 3; hi = [-1e9] * 3
    for t in g["triangles"]:
        for p in t:
            x, yy, z = p[0] * sc[0], p[1] * sc[1], p[2] * sc[2]
            q = [c * x - s * yy + pose[0], s * x + c * yy + pose[1], z + pose[2]]
            for k in range(3):
                lo[k] = min(lo[k], q[k]); hi[k] = max(hi[k], q[k])
    return lo, hi


class DaeMatrixTests(unittest.TestCase):
    def test_devices_above_ground(self):
        # after matrix convention fix, table/cabinet/lathe must not be below z=0
        for n in ("table_1", "table_2", "cabinet_1", "cabinet_2", "9", "12"):
            lo, hi = world_bbox(n)
            self.assertGreaterEqual(lo[2], -0.02, f"{n} below ground: {lo}")

    def test_table_slab_is_vertical_correct(self):
        # table_1 local y dimension becomes world z height (0.787m) not negative
        lo, hi = world_bbox("table_1")
        self.assertAlmostEqual(hi[2], 0.7874, delta=0.01)
        self.assertAlmostEqual(lo[2], 0.0, delta=0.01)


if __name__ == "__main__":
    unittest.main()
