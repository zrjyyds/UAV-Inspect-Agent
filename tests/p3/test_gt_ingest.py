import json
import os
import shutil
import tempfile
import unittest

from p3_semantic.dataset import load_sample, validate_dataset
from p3_semantic.gt_ingest import GTError, ingest_capture


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CAP = os.path.join(ROOT, "outputs", "p3_gt_run_20261123T070926Z", "capture")


class GTIngestTests(unittest.TestCase):
    def test_real_gt_ingest_and_readback(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "ds")
            saved = ingest_capture(CAP, out, "gt-test", "gt-run")
            s = load_sample(saved["sample_dir"])
            self.assertEqual(s.meta["label_source"], "GAZEBO_RAY_COLLISION")
            self.assertEqual(len(s.points), 2958)
            self.assertEqual(int((s.semantic_id == 1).sum()), 2178)
            self.assertEqual(int((s.semantic_id == 2).sum()), 644)
            self.assertEqual(int((s.semantic_id == 3).sum()), 136)
            self.assertEqual(int((s.semantic_id == 0).sum()), 0)
            self.assertTrue(s.label_valid.all())
            self.assertTrue((s.instance_id[s.semantic_id == 1] == 1).all())
            rows = validate_dataset(out)
            self.assertEqual(rows[0]["status"], "PASS")

    def _corrupt(self, **changes):
        d = tempfile.mkdtemp()
        cap = os.path.join(d, "cap")
        shutil.copytree(CAP, cap)
        p = os.path.join(cap, "labels.json")
        obj = json.load(open(p))
        obj.update(changes)
        with open(p, "w") as f:
            json.dump(obj, f)
        return d, cap

    def test_scan_id_mismatch_rejected(self):
        d, cap = self._corrupt(scan_id=999, published_point_count=1)
        try:
            with self.assertRaises(GTError):
                ingest_capture(cap, os.path.join(d, "out"), "x")
        finally:
            shutil.rmtree(d)

    def test_semantic_mapping_corruption_rejected(self):
        d, cap = self._corrupt(mapping_version="tampered")
        try:
            with self.assertRaises(GTError):
                ingest_capture(cap, os.path.join(d, "out"), "x")
        finally:
            shutil.rmtree(d)

    def test_duplicate_output_or_ray_rejected(self):
        d, cap = self._corrupt()
        try:
            p = os.path.join(cap, "labels.json")
            obj = json.load(open(p))
            obj["points"][1]["output_point_index"] = 0
            with open(p, "w") as f:
                json.dump(obj, f)
            with self.assertRaises(GTError):
                ingest_capture(cap, os.path.join(d, "out"), "x")
        finally:
            shutil.rmtree(d)

    def test_missing_label_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            cap = os.path.join(d, "cap")
            shutil.copytree(CAP, cap)
            os.remove(os.path.join(cap, "labels.json"))
            with self.assertRaises(GTError):
                ingest_capture(cap, os.path.join(d, "out"), "x")


if __name__ == "__main__":
    unittest.main()

