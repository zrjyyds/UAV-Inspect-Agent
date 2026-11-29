import os
import sys
import tempfile
import unittest


class Cap12DraftTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="cap12_draft_")
        self.db = os.path.join(self.dir, "drafts.db")
        os.environ["CAP12_DRAFT_DB"] = self.db
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "p3_web"))
        import draft_store
        draft_store.init()

    def test_create_list_get_cas_restore(self):
        import draft_store
        a = draft_store.create("random10", "A", [{"x": 0, "y": 4, "z": 2, "yaw": 0}])
        b = draft_store.create("random10", "B", [{"x": 0, "y": 0, "z": 3, "yaw": 0}])
        self.assertEqual([d["name"] for d in draft_store.list_room("random10")], ["B", "A"])
        got = draft_store.get(a["draft_id"])
        self.assertEqual(got["stations"][0]["x"], 0.0)
        u1 = draft_store.update(a["draft_id"], 1, "A", [{"x": 1, "y": 1, "z": 2, "yaw": 0}])
        self.assertEqual(u1["version"], 2)
        with self.assertRaises(Exception) as e:
            draft_store.update(a["draft_id"], 1, "A", [{"x": 2, "y": 2, "z": 2, "yaw": 0}])
        self.assertIn("version conflict", str(e.exception))
        r = draft_store.restore(a["draft_id"], 1)
        self.assertEqual(r["version"], 3)
        self.assertEqual(r["stations"][0]["x"], 0.0)

    def test_delete_soft(self):
        import draft_store
        a = draft_store.create("random10", "A", [{"x": 0, "y": 4, "z": 2, "yaw": 0}])
        r = draft_store.delete(a["draft_id"], 1)
        self.assertTrue(r["deleted"])
        self.assertEqual(draft_store.list_room("random10"), [])
        with self.assertRaises(Exception) as e:
            draft_store.get(a["draft_id"])
        self.assertIn("not found", str(e.exception))

    def test_room_isolation_and_status(self):
        import draft_store
        draft_store.create("random10", "A", [])
        self.assertEqual(draft_store.list_room("random0"), [])
        with self.assertRaises(Exception) as e:
            draft_store.create("random10", "A", [])
        self.assertIn("同名草稿已存在", str(e.exception))


if __name__ == "__main__":
    unittest.main()
