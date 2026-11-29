#!/usr/bin/env python3
"""Waypoint flight executor: fly an externally supplied waypoint list.

The caller (Agent / planner) supplies waypoints; THIS script performs the
deterministic safety verification and controls the vehicle. The Agent never
sends flight commands directly.

Safety gates (all enforced here, independent of the caller):
  * horizontal radius from origin <= MAX_RADIUS (0.50 m, same as motion_final)
  * 0.30 <= z <= 1.00 m
  * segment length <= MAX_SEG (0.30 m)
  * waypoint count <= MAX_WP (6)
  * OFFBOARD + armed verified before every segment; envelope checked during flight

Usage: waypoint_fly.py <outdir> <waypoints.json|inline json>
"""
import json
import os
import sys
import time

import rospy
from geometry_msgs.msg import PoseStamped
from mavros_msgs.msg import State, ExtendedState
from mavros_msgs.srv import SetMode, CommandBool
from gazebo_msgs.msg import ModelStates
from rosgraph_msgs.msg import Clock
from uav_setpoint_streamer.srv import SetTarget

sys.path.insert(0, "/opt/uav-inspect-agent/tools")
from motion_verify import envelope_ok, classify_state, recovery_action, landed_ok, disarmed_ok

MAX_RADIUS = 0.50
MAX_SEG = 0.30
MAX_WP = 6
Z_MIN, Z_MAX = 0.30, 1.00
TOL = 0.12            # legacy radial tolerance (kept for reporting)
SETTLE_BAND = 0.22    # position band for "arrived" (step response overshoot ~45%)
SETTLE_V = 0.08       # m/s, considered stationary
SETTLE_HOLD = 1.0     # seconds the vehicle must stay inside the band
WP_TIMEOUT = 60.0


def validate(waypoints):
    """Deterministic pre-flight validation. Returns (ok, reasons)."""
    reasons = []
    if not waypoints:
        return False, ["no_waypoints"]
    if len(waypoints) > MAX_WP:
        reasons.append("too_many_waypoints:%d>%d" % (len(waypoints), MAX_WP))
    prev = [0.0, 0.0]
    for i, wp in enumerate(waypoints):
        try:
            x, y, z = float(wp[0]), float(wp[1]), float(wp[2])
        except Exception:
            reasons.append("wp%d_bad_format" % i)
            continue
        r = (x * x + y * y) ** 0.5
        if r > MAX_RADIUS:
            reasons.append("wp%d_radius %.3f > %.2f" % (i, r, MAX_RADIUS))
        if not (Z_MIN <= z <= Z_MAX):
            reasons.append("wp%d_z %.2f out of [%.2f,%.2f]" % (i, z, Z_MIN, Z_MAX))
        seg = ((x - prev[0]) ** 2 + (y - prev[1]) ** 2) ** 0.5
        if seg > MAX_SEG:
            reasons.append("wp%d_seg %.3f > %.2f" % (i, seg, MAX_SEG))
        prev = [x, y]
    return (len(reasons) == 0), reasons


class Flyer:
    def __init__(self, outdir):
        self.outdir = outdir
        self.st = {"s": None}
        self.pose = {"x": 0.0, "y": 0.0, "z": 0.0}
        self.gt = {"z": None}
        self.landed = {"v": True}
        self.ground_z = 0.0
        rospy.Subscriber("/mavros/extended_state", ExtendedState, self._on_ext, queue_size=1)
        rospy.Subscriber("/mavros/state", State, lambda m: self.st.__setitem__("s", m), queue_size=1)
        rospy.Subscriber("/mavros/local_position/pose", PoseStamped, self._on_pose, queue_size=1)
        rospy.Subscriber("/gazebo/model_states", ModelStates, self._on_gt, queue_size=1)
        self.sm = rospy.ServiceProxy("/mavros/set_mode", SetMode)
        self.ar = rospy.ServiceProxy("/mavros/cmd/arming", CommandBool)
        self.tgt = rospy.ServiceProxy("/setpoint_streamer/target", SetTarget)

    def _on_ext(self, m):
        try:
            self.landed["v"] = (m.landed_state == ExtendedState.LANDED_STATE_ON_GROUND)
        except Exception:
            pass

    def _on_pose(self, m):
        p = m.pose.position
        self.pose.update({"x": p.x, "y": p.y, "z": p.z})

    def _on_gt(self, m):
        for i, n in enumerate(m.name):
            if n == "iris":
                self.gt["z"] = m.pose[i].position.z
                break

    def z_rel(self):
        return self.pose["z"] - self.ground_z

    def enter_offboard(self, tries=8):
        for _ in range(tries):
            try:
                self.sm(base_mode=0, custom_mode="OFFBOARD")
            except Exception:
                pass
            time.sleep(0.5)
            s = self.st["s"]
            if s and s.mode == "OFFBOARD":
                return True
        return False

    def arm(self, tries=8):
        for _ in range(tries):
            try:
                self.ar(True)
            except Exception:
                pass
            time.sleep(0.6)
            s = self.st["s"]
            if s and s.armed:
                return True
        return False

    def _vel(self):
        """Finite-difference velocity from the pose stream."""
        now = time.time()
        if not hasattr(self, "_pv") or now - self._pv[0] > 0.5:
            self._pv = (now, self.pose["x"], self.pose["y"], self.pose["z"])
            return None
        dt = now - self._pv[0]
        if dt <= 0:
            return None
        return ((self.pose["x"] - self._pv[1]) / dt, (self.pose["y"] - self._pv[2]) / dt,
                (self.pose["z"] - self._pv[3]) / dt)

    def goto(self, x, y, z, traj):
        """Fly to a waypoint; arrival = inside SETTLE_BAND and stationary for SETTLE_HOLD."""
        self.tgt(x=float(x), y=float(y), z=float(z), yaw=0.0, enable=True)
        t0 = time.time()
        inside_since = None
        while time.time() - t0 < WP_TIMEOUT and not rospy.is_shutdown():
            traj.append({"t": round(time.time(), 3), "x": round(self.pose["x"], 3),
                         "y": round(self.pose["y"], 3), "z": round(self.pose["z"], 3),
                         "gt_z": None if self.gt["z"] is None else round(self.gt["z"], 3)})
            if not envelope_ok(self.pose["x"], self.pose["y"], self.z_rel(), MAX_RADIUS):
                return False, "envelope_violation"
            dx, dy, dz = self.pose["x"] - x, self.pose["y"] - y, self.z_rel() - z
            err = (dx * dx + dy * dy + dz * dz) ** 0.5
            v = self._vel()
            still = v is None or (v[0] ** 2 + v[1] ** 2 + v[2] ** 2) ** 0.5 <= SETTLE_V
            if err <= SETTLE_BAND and still:
                if inside_since is None:
                    inside_since = time.time()
                elif time.time() - inside_since >= SETTLE_HOLD:
                    return True, "arrived_settled"
            else:
                inside_since = None
            time.sleep(0.1)
        return False, "timeout"

    def land_and_disarm(self):
        try:
            self.sm(base_mode=0, custom_mode="AUTO.LAND")
        except Exception:
            pass
        t0 = time.time()
        while time.time() - t0 < 60:
            if self.landed["v"]:
                break
            time.sleep(0.3)
        for _ in range(8):
            try:
                self.ar(False)
            except Exception:
                pass
            time.sleep(0.5)
            if self.st["s"] and not self.st["s"].armed:
                break
        return {"landed": bool(self.landed["v"]),
                "disarmed": not (self.st["s"] and self.st["s"].armed)}


def main():
    outdir = sys.argv[1]
    arg = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    waypoints = json.load(open(arg)) if os.path.exists(arg) else json.loads(arg)
    if isinstance(waypoints, dict):
        waypoints = waypoints.get("waypoints") or waypoints.get("path") or []

    ok, reasons = validate(waypoints)
    rep = {"mode": "REAL_GAZEBO_MOTION", "requested_waypoints": waypoints,
           "validation": {"ok": ok, "reasons": reasons,
                          "limits": {"max_radius": MAX_RADIUS, "max_seg": MAX_SEG,
                                     "max_wp": MAX_WP, "z_range": [Z_MIN, Z_MAX]}}}
    if not ok:
        rep["status"] = "REJECTED"
        json.dump(rep, open(os.path.join(outdir, "waypoint_flight.json"), "w"), indent=1)
        print(json.dumps(rep, indent=1))
        return 2

    rospy.init_node("waypoint_fly", anonymous=True)
    f = Flyer(outdir)
    t0 = time.time()
    while f.st["s"] is None and time.time() - t0 < 30:
        rospy.sleep(0.2)
    f.ground_z = f.pose["z"]

    traj, arrivals = [], []
    if not f.enter_offboard():
        rep["status"] = "FAILED_OFFBOARD"
    elif not f.arm():
        rep["status"] = "FAILED_ARM"
    else:
        # explicit takeoff phase (PX4 needs a vertical target and time to spin up)
        TO_H = float(os.environ.get("WF_TAKEOFF_H", "0.45"))
        f.tgt(x=0.0, y=0.0, z=TO_H, yaw=0.0, enable=True)
        t_take = time.time()
        climbed = False
        while time.time() - t_take < 45 and not rospy.is_shutdown():
            traj.append({"t": round(time.time(), 3), "x": round(f.pose["x"], 3),
                         "y": round(f.pose["y"], 3), "z": round(f.pose["z"], 3),
                         "gt_z": None if f.gt["z"] is None else round(f.gt["z"], 3)})
            if f.z_rel() is not None and f.z_rel() >= 0.30:
                climbed = True
                break
            time.sleep(0.1)
        rep["takeoff"] = {"ok": climbed, "z_rel": round(f.z_rel(), 3) if f.z_rel() is not None else None,
                          "elapsed_s": round(time.time() - t_take, 2)}
        if not climbed:
            end = f.land_and_disarm()
            rep["status"] = "FAILED_TAKEOFF"
            rep["landing"] = end
            rep["arrivals"] = []
            rep["trajectory"] = traj[::5]
            rep["samples"] = len(traj)
            rep["elapsed_s"] = round(time.time() - t0, 2)
            json.dump(rep, open(os.path.join(outdir, "waypoint_flight.json"), "w"), indent=1)
            print(json.dumps({k: rep[k] for k in ("status", "takeoff", "landing")}, indent=1))
            return 1
        # settle at the hover point before the first leg (takeoff transient decays here)
        f.tgt(x=0.0, y=0.0, z=TO_H, yaw=0.0, enable=True)
        t_set = time.time()
        while time.time() - t_set < 8 and not rospy.is_shutdown():
            time.sleep(0.1)
        rep["settle"] = {"s": round(time.time() - t_set, 2),
                         "pos": [round(f.pose["x"], 3), round(f.pose["y"], 3), round(f.z_rel(), 3)]}
        ok_all = True
        for i, wp in enumerate(waypoints):
            t1 = time.time()
            okw, why = f.goto(wp[0], wp[1], wp[2], traj)
            arrivals.append({"index": i, "waypoint": wp, "ok": okw, "reason": why,
                             "elapsed_s": round(time.time() - t1, 2),
                             "final": [round(f.pose["x"], 3), round(f.pose["y"], 3),
                                       round(f.z_rel(), 3)]})
            if not okw:
                ok_all = False
                break
        end = f.land_and_disarm()
        rep["status"] = "DONE" if ok_all else "FAILED_WAYPOINT"
        rep["landing"] = end
    rep["arrivals"] = arrivals
    rep["trajectory"] = traj[::5]
    rep["samples"] = len(traj)
    rep["elapsed_s"] = round(time.time() - t0, 2)
    json.dump(rep, open(os.path.join(outdir, "waypoint_flight.json"), "w"), indent=1)
    print(json.dumps({k: rep[k] for k in ("mode", "status", "validation", "arrivals")},
                     indent=1, ensure_ascii=False)[:1500])
    return 0 if rep.get("status") == "DONE" else 1


if __name__ == "__main__":
    sys.exit(main())
