import importlib.util
import os
import sys
import unittest

ROOT = "/opt/uav-inspect-agent"


class TransformContractTests(unittest.TestCase):
    def test_cap07_table_dae_no_negative_z(self):
        # after matrix fix, table_1 DAE local bbox z must not be inverted
        spec = importlib.util.spec_from_file_location(
            "cap07_resolver", os.path.join(ROOT, "p3_gazebo_gt/cap07_resolver.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        info = m.dae_info("model://table_1/meshes/table_1.dae")
        self.assertIsNotNone(info.get("raw_bbox"))
        zmin = info["raw_bbox"][0][2]
        self.assertGreaterEqual(zmin, -0.01, info["raw_bbox"])

    def test_transform_contract_matrix_row(self):
        spec = importlib.util.spec_from_file_location(
            "transform_contract", os.path.join(ROOT, "p3_gazebo_gt/transform_contract.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        M = m.xml_matrix_row("1 0 0 0 0 0 -1 0 0 1 0 0 0 0 0 1")
        # 90 deg about X: z -> y
        p = m.apply_matrix(M, [0.0, 0.0, 2.0])
        self.assertAlmostEqual(p[1], -2.0)
        self.assertAlmostEqual(p[2], 0.0)


if __name__ == "__main__":
    unittest.main()
