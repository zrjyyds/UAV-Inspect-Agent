import json
import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PAGE = os.path.join(ROOT, "p3_web", "index.html")
SERVER = os.path.join(ROOT, "p3_web", "server.py")
CATALOG = os.path.join(ROOT, "p3_gazebo_gt", "industrial_catalog.json")


class Capture03ContractTests(unittest.TestCase):
    def test_replay_lock_state_machine(self):
        s = open(PAGE).read()
        for token in ("REPLAY_LOCKED", "viewMode", "renderIdentity", "replaySelection",
                      "requestSeq", "backlive", "renderFrame", "live frame ignored",
                      "STATIC_SENSOR", "UAV"):
            self.assertIn(token, s)
        self.assertIn("if(source==='LIVE'&&state.viewMode==='REPLAY_LOCKED')", s)

    def test_server_identity_and_history_contract(self):
        s = open(SERVER).read()
        for token in ("/api/history", "/api/frame", "/api/scenes", "scene not in run",
                      "server_seq", "frame_uid", "sensor_pose", "pose_provenance"):
            self.assertIn(token, s)
        c = json.load(open(CATALOG))
        self.assertEqual(len(c["scenes"]), 2)
        self.assertEqual({x["scene_id"] for x in c["scenes"]}, {"sceneA", "sceneB"})

    def test_batch_run_identity(self):
        p = os.path.join(ROOT, "outputs", "industrial_capture",
                         "20261123T094812Z", "summary.json")
        s = json.load(open(p))
        self.assertEqual(s["selected_scene_ids"], ["sceneB", "sceneA"])
        self.assertEqual([x["scene_id"] for x in s["scenes"]], ["sceneB", "sceneA"])
        for x in s["scenes"]:
            self.assertEqual(x["frames"], 5)
            self.assertEqual(x["readback"], "PASS")


if __name__ == "__main__":
    unittest.main()
