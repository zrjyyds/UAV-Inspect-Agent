import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUN = os.path.join(ROOT, "outputs", "industrial_capture", "20261123T092246Z")
WS = os.path.join(ROOT, "outputs", "p3_web_ws_20261123T092246Z", "ws_events.json")


class IndustrialCaptureTests(unittest.TestCase):
    def test_two_worlds_five_frames_and_readback(self):
        s = json.load(open(os.path.join(RUN, "summary.json")))
        self.assertEqual(s["status"], "COMPLETE")
        self.assertEqual(len(s["scenes"]), 2)
        self.assertEqual({r["scene_id"] for r in s["scenes"]}, {"sceneA", "sceneB"})
        self.assertEqual([r["points"] for r in s["scenes"]], [55690, 60870])
        for r in s["scenes"]:
            self.assertEqual(r["frames"], 5)
            self.assertEqual(r["readback"], "PASS")
            rb = json.load(open(os.path.join(RUN, r["scene_id"], "readback.json")))
            self.assertEqual((rb["total_source"], rb["total_read"], rb["total_mismatch"]),
                             (10, 10, 0))

    def test_p3_classes(self):
        import numpy as np
        for scene, total, expected in (
                ("sceneA", 55690, {1: 10950, 2: 29640, 3: 15100}),
                ("sceneB", 60870, {1: 9150, 2: 35240, 3: 16480})):
            d = os.path.join(RUN, scene, "p3_dataset", "samples")
            got, n = {1: 0, 2: 0, 3: 0}, 0
            for name in os.listdir(d):
                z = np.load(os.path.join(d, name, "points.npz"))
                n += len(z["points"])
                for c in got:
                    got[c] += int((z["semantic_id"] == c).sum())
            self.assertEqual(n, total)
            self.assertEqual(got, expected)

    def test_websocket_live_stream_both_scenes(self):
        r = json.load(open(WS))
        frames = r["frames"]
        self.assertEqual(len(frames), 10)
        self.assertEqual([x["scene_id"] for x in frames],
                         ["sceneA"] * 5 + ["sceneB"] * 5)
        self.assertEqual([x["frame_index"] for x in frames],
                         [0, 1, 2, 3, 4, 0, 1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
