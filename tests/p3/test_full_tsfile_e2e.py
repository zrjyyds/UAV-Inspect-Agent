import json
import os
import unittest

from p3_semantic.dataset import validate_dataset


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.join(ROOT, "outputs", "p3_full_tsfile_20261123T075423Z")


class FullTsFileTests(unittest.TestCase):
    def test_20_frames_40_messages_59987_points(self):
        m = json.load(open(os.path.join(D, "full_manifest.json")))
        self.assertEqual(m["frames"], 20)
        self.assertEqual(m["messages"], 40)
        self.assertEqual(m["total_points"], 59987)
        self.assertEqual(m["class_totals"], {"0": 0, "1": 42021, "2": 15748, "3": 2218})
        self.assertEqual(m["readback"]["total_source"], 40)
        self.assertEqual(m["readback"]["total_read"], 40)
        self.assertEqual(m["readback"]["total_mismatch"], 0)
        self.assertEqual(m["readback"]["status"], "PASS")
        self.assertEqual(len(validate_dataset(D)), 20)
        self.assertEqual(len({r["frame_uid"] for r in m["frames_rows"]}), 20)
        for r in m["frames_rows"]:
            self.assertIn(r["scene_id"], {"sceneA", "sceneB", "sceneC", "sceneD"})
            self.assertGreater(r["point_count"], 0)

    def test_source_data_sha_and_frame_identity(self):
        m = json.load(open(os.path.join(D, "full_manifest.json")))
        for r in m["frames_rows"]:
            self.assertRegex(r["source_data_sha"], r"^[0-9a-f]{64}$")
            self.assertEqual(r["frame_uid"].split("/")[-1], f"{r['frame_index']:02d}")
        self.assertIn("original whole-message wire bytes were not saved", m["source_wire_note"])


if __name__ == "__main__":
    unittest.main()
