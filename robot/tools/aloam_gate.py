#!/usr/bin/env python3
"""A-LOAM start gate: launch A-LOAM only after a real, stable hover.

Waits for: armed + OFFBOARD + altitude above threshold + low horizontal speed
held for a few seconds, then starts the A-LOAM launch. This replaces the fixed
25 s delay so the CPU-heavy SLAM stack never competes with the takeoff phase.
"""
import subprocess
import sys
import time

import rospy
from geometry_msgs.msg import PoseStamped
from mavros_msgs.msg import State

ROOT = "/opt/uav-inspect-agent"
Z_GATE = 0.25          # metres above the takeoff baseline
V_GATE = 0.15          # m/s horizontal speed
HOLD_S = 3.0           # must hold the condition this long
BASELINE = {"z": None}


class Gate:
    def __init__(self):
        self.state = None
        self.pose = None
        rospy.Subscriber("/mavros/state", State, self._on_state)
        rospy.Subscriber("/mavros/local_position/pose", PoseStamped, self._on_pose)

    def _on_state(self, msg):
        self.state = msg

    def _on_pose(self, msg):
        self.pose = msg

    def z_rel(self):
        if not self.pose:
            return None
        z = self.pose.pose.position.z
        if BASELINE["z"] is None:
            BASELINE["z"] = z
        return abs(z - BASELINE["z"])

    def speed(self):
        if not self.pose:
            return None
        v = self.pose.pose.position
        return (v.x ** 2 + v.y ** 2) ** 0.5


def main():
    out_log = sys.argv[1] if len(sys.argv) > 1 else "/tmp/aloam_gate.log"
    rospy.init_node("aloam_gate", anonymous=True)
    g = Gate()
    t0 = time.time()
    ok_since = None
    while not rospy.is_shutdown() and time.time() - t0 < 600:
        z, v = g.z_rel(), g.speed()
        st = g.state
        ready = (st is not None and st.armed and st.mode == "OFFBOARD"
                 and z is not None and z > Z_GATE and v is not None and v < V_GATE)
        if ready:
            if ok_since is None:
                ok_since = time.time()
            if time.time() - ok_since >= HOLD_S:
                print("GATE_OPEN z_rel=%.3f v=%.3f mode=%s after %.1fs"
                      % (z, v, st.mode, time.time() - t0), flush=True)
                with open(out_log, "a") as f:
                    f.write("GATE_OPEN z_rel=%.3f v=%.3f t=%.1f\n" % (z, v, time.time() - t0))
                subprocess.Popen(
                    ["bash", "-c",
                     "source %s/scripts/env.sh; export ROS_MASTER_URI=http://127.0.0.1:11345; "
                     "roslaunch %s/launch/aloam_g3.launch rviz:=false" % (ROOT, ROOT)],
                    stdout=open(out_log.replace(".log", "_launch.log"), "w"),
                    stderr=subprocess.STDOUT, start_new_session=True)
                return 0
        else:
            ok_since = None
        time.sleep(0.2)
    print("GATE_TIMEOUT", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
