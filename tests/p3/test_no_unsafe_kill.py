"""Lint: no name-based global process killing outside the quarantined set."""
import os
import re
import unittest

ROOT = "/opt/uav-inspect-agent"
SCRIPTS = os.path.join(ROOT, "scripts")
TOOLS = os.path.join(ROOT, "tools")
PATTERN = re.compile(r"(pkill\s+-f|killall|ps -eo[^\n]*grep[^\n]*awk[^\n]*kill)")
ALLOWLIST = {"_safe_kill.sh", "proj_cleanup.sh"}


def _scan(dirpath, exts):
    bad = []
    for name in sorted(os.listdir(dirpath)):
        if not name.endswith(exts):
            continue
        if name in ALLOWLIST:
            continue
        path = os.path.join(dirpath, name)
        with open(path, errors="ignore") as f:
            text = f.read()
        if "QUARANTINED by INCIDENT-002" in text:
            continue                     # permanently blocked, cannot run
        for i, line in enumerate(text.splitlines(), 1):
            if PATTERN.search(line) and not line.strip().startswith("#"):
                bad.append({"file": os.path.relpath(path, ROOT), "line": i,
                            "code": line.strip()[:120]})
    return bad


class NoUnsafeKillTests(unittest.TestCase):
    def test_scripts_have_no_name_based_kill(self):
        bad = _scan(SCRIPTS, (".sh",))
        self.assertEqual(bad, [], "name-based kill left in scripts: %s" % bad[:5])

    def test_pipeline_scripts_use_pidfile(self):
        for name in ("sim_ready.sh", "flight_wp.sh", "joint_fix3.sh"):
            text = open(os.path.join(SCRIPTS, name), errors="ignore").read()
            self.assertIn("sim_pids.txt", text, "%s should clean up via PID file" % name)

    def test_quarantined_scripts_refuse(self):
        import subprocess
        out = subprocess.run(["bash", os.path.join(SCRIPTS, "joint_one.sh"), "1"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 90)
        self.assertIn("BLOCKED", out.stdout)


if __name__ == "__main__":
    unittest.main()
