import json
import os
import tempfile
import unittest

import numpy as np
import rosbag

from p2_tsfile.query import TsFileQuery
from p3_semantic.dataset import DatasetError, load_sample, validate_dataset
from p3_semantic.preprocess import DecodeError, decode_frame, save_sample
from p3_semantic.preprocess import preprocess_topic
from p2_tsfile.query import PointCloudFrame


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P2 = os.path.join(ROOT, "outputs", "p2_bag_tsfile_20261123T062017Z")
BAG = os.path.join(ROOT, "bags", "G3_multitopic_20261122T065940Z.bag")


class PreprocessTests(unittest.TestCase):
    def test_real_first_mid_last_oracle(self):
        q = TsFileQuery(P2)
        rows = q.query("/iris_0/velodyne_points")
        sel = sorted({0, len(rows) // 2, len(rows) - 1})
        oracle = {}
        with rosbag.Bag(BAG, "r") as bag:
            for topic, msg, _t in bag.read_messages():
                if topic == "/iris_0/velodyne_points":
                    oracle[msg.header.stamp.secs * 10**9 + msg.header.stamp.nsecs] = msg
        for idx in sel:
            frame = q.pointcloud("/iris_0/velodyne_points", rows[idx])
            cloud = decode_frame(frame)
            self.assertEqual(len(cloud.points), frame.width * frame.height)
            self.assertEqual(cloud.source_point_index.tolist(), list(range(len(cloud.points))))
            self.assertEqual(cloud.raw_payload, frame.data)
            src = oracle[frame.source_stamp_ns]
            self.assertEqual(cloud.raw_payload, bytes(src.data))
            self.assertEqual(cloud.frame.fields, [
                {"name": x.name, "offset": int(x.offset), "datatype": int(x.datatype), "count": int(x.count)}
                for x in src.fields
            ])
            self.assertEqual(cloud.points.shape, (len(cloud.points), 3))
            self.assertTrue(cloud.valid_mask.all())

    def test_save_load_unlabeled_contract(self):
        q = TsFileQuery(P2)
        frame = q.pointcloud("/iris_0/velodyne_points", q.query("/iris_0/velodyne_points", limit=1)[0])
        cloud = decode_frame(frame)
        with tempfile.TemporaryDirectory() as d:
            saved = save_sample(cloud, d, "ds-test", "run-test", P2)
            s = load_sample(saved["sample_dir"])
            self.assertEqual(s.meta["label_source"], "UNLABELED")
            self.assertTrue((s.semantic_id == 0).all())
            self.assertTrue((s.instance_id == -1).all())
            self.assertEqual(len(s.points), len(s.source_point_index))
            rows = validate_dataset(d)
            self.assertEqual(rows[0]["status"], "PASS")

    def test_synthetic_bigendian_count2_padding_nan_empty_truncated(self):
        fields = [
            {"name": "x", "offset": 0, "datatype": 7, "count": 1},
            {"name": "y", "offset": 4, "datatype": 7, "count": 1},
            {"name": "z", "offset": 8, "datatype": 7, "count": 1},
            {"name": "normal", "offset": 12, "datatype": 7, "count": 2},
        ]
        dtype = np.dtype([("x", ">f4"), ("y", ">f4"), ("z", ">f4"), ("normal", ">f4", (2,))])
        arr = np.zeros(1, dtype=dtype)
        arr["x"], arr["y"], arr["z"] = 1.0, 2.0, 3.0
        arr["normal"][0] = [4.0, 5.0]
        data = arr.tobytes() + b"\x00" * 4
        frame = PointCloudFrame(
            "/synthetic", 7, 100, 9, "sensor", 0, 100, fields, 1, 1,
            24, 24, True, True, len(data), "sha", data,
        )
        cloud = decode_frame(frame)
        self.assertTrue(cloud.organized is False)
        self.assertEqual(cloud.points.tolist(), [[1.0, 2.0, 3.0]])
        self.assertEqual(cloud.extras["normal"].tolist(), [[4.0, 5.0]])
        self.assertIn("normal", cloud.unknown_fields)
        # NaN is preserved but invalid.
        arr["z"] = np.nan
        frame2 = PointCloudFrame("/synthetic", 8, 101, 9, "sensor", 0, 101, fields, 1, 1,
                                 24, 24, True, True, len(data), "sha", arr.tobytes() + b"\x00" * 4)
        self.assertFalse(decode_frame(frame2).valid_mask[0])
        # Empty cloud.
        empty = PointCloudFrame("/empty", 9, 102, 0, "sensor", 0, 102, fields, 0, 0,
                                24, 0, False, True, 0, "sha", b"")
        self.assertEqual(len(decode_frame(empty).points), 0)
        # Truncated.
        bad = PointCloudFrame("/bad", 10, 103, 0, "sensor", 0, 103, fields, 1, 1,
                              24, 24, False, True, 8, "sha", b"12345678")
        with self.assertRaises(DecodeError):
            decode_frame(bad)

    def test_bad_label_sample_rejected(self):
        q = TsFileQuery(P2)
        frame = q.pointcloud("/iris_0/velodyne_points", q.query("/iris_0/velodyne_points", limit=1)[0])
        with tempfile.TemporaryDirectory() as d:
            saved = save_sample(decode_frame(frame), d, "ds", "run", P2)
            p = os.path.join(saved["sample_dir"], "points.npz")
            z = dict(np.load(p, allow_pickle=False))
            z["semantic_id"] = np.full_like(z["semantic_id"], 99)
            np.savez_compressed(p, **z)
            with self.assertRaises(DatasetError):
                load_sample(saved["sample_dir"])

    def test_real_cli_style_first_mid_last(self):
        with tempfile.TemporaryDirectory() as d:
            out = preprocess_topic(P2, d, "ds-cli", "run-cli", "/iris_0/velodyne_points")
            self.assertEqual(len(out), 3)
            self.assertEqual(len(validate_dataset(d)), 3)


if __name__ == "__main__":
    unittest.main()
