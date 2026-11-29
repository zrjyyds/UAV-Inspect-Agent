"""Safety tests for the project process guard (dummy processes only)."""
import os
import signal
import subprocess
import sys
import time
import unittest

ROOT = "/opt/uav-inspect-agent"
sys.path.insert(0, os.path.join(ROOT, "tools"))
import proc_guard as G  # noqa: E402


class ProcGuardTests(unittest.TestCase):
    def setUp(self):
        G.REGISTRY = "/tmp/proc_guard_test_%d.json" % os.getpid()
        try:
            os.unlink(G.REGISTRY)
        except OSError:
            pass
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            try:
                os.kill(p.pid, signal.SIGKILL)
            except Exception:
                pass
        for p in self.procs:
            try:
                p.wait(timeout=2)
            except Exception:
                pass
        try:
            os.unlink(G.REGISTRY)
        except OSError:
            pass

    def _spawn(self):
        p = subprocess.Popen(["sleep", "120"], start_new_session=True)
        self.procs.append(p)
        time.sleep(0.2)
        return p

    def test_register_and_verify(self):
        p = self._spawn()
        e, err = G.register("t1", p.pid, "task1")
        self.assertEqual(err, "")
        self.assertTrue(G.verify(e)[0])

    def test_only_registered_is_killed(self):
        a, b = self._spawn(), self._spawn()
        G.register("t2", a.pid, "task2")
        out = G.kill(name="t2")
        self.assertEqual(out[0]["action"], "killed")
        a.wait(timeout=5)
        self.assertFalse(G.is_alive(a.pid))
        self.assertTrue(G.is_alive(b.pid))

    def test_pid_reuse_refused(self):
        p = self._spawn()
        e, _ = G.register("t3", p.pid, "task3")
        reg = G._load()
        for x in reg["entries"]:
            if x["name"] == "t3":
                x["starttime"] += 999
        G._save(reg)
        out = G.kill(name="t3")
        self.assertEqual(out[0]["action"], "refused")
        self.assertEqual(out[0]["reason"], "pid_reused")
        self.assertTrue(G.is_alive(p.pid))

    def test_cmdline_mismatch_refused(self):
        p = self._spawn()
        G.register("t4", p.pid, "task4")
        reg = G._load()
        for x in reg["entries"]:
            if x["name"] == "t4":
                x["cmdline_sha"] = "0" * 16
        G._save(reg)
        out = G.kill(name="t4")
        self.assertEqual(out[0]["reason"], "cmdline_mismatch")
        self.assertTrue(G.is_alive(p.pid))

    def test_unknown_name_noop(self):
        self.assertEqual(G.kill(name="does-not-exist"), [])

    def test_gone_process_entry_removed(self):
        p = self._spawn()
        G.register("t5", p.pid, "task5")
        os.kill(p.pid, signal.SIGKILL)
        time.sleep(0.5)
        out = G.kill(name="t5")
        self.assertEqual(out[0]["action"], "refused")
        self.assertEqual(out[0]["reason"], "process_gone")


if __name__ == "__main__":
    unittest.main()
