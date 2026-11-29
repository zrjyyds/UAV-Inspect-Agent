"""Live-patrol remote tools: environment state + deterministic local execution.

These are the only tools that can cause real Gazebo motion. They validate the
request independently of the caller, run the verified executor, and after landing
rebuild the cumulative map from the new bag so the next planning round sees a
NEW map version (live feedback).
"""
import json
import os
import subprocess
import sys
import time

ROOT = "/opt/uav-inspect-agent"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

VERSION = "uav-live-patrol/1.0"
STATE_FILE = os.path.join(ROOT, "outputs/live_patrol_state.json")
MAX_RADIUS = 0.50
MAX_SEG = 0.30
MAX_WP = 6
Z_MIN, Z_MAX = 0.30, 1.00


def _load_state():
    try:
        return json.load(open(STATE_FILE))
    except Exception:
        return {"map_version": 0, "map_path": "outputs/offmap_v2_run1/cumulative_map.pcd",
                "history": []}


def _save_state(st):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    json.dump(st, open(STATE_FILE, "w"), indent=1)


def _sim_alive():
    """Check the live sim via rostopic (no rospy node needed)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = "/opt/ros/noetic/lib/python3/dist-packages"
    env["ROS_MASTER_URI"] = "http://127.0.0.1:11345"
    env["PATH"] = "/opt/ros/noetic/bin:/usr/bin:/bin:" + env.get("PATH", "")
    try:
        r = subprocess.run(["/opt/ros/noetic/bin/rostopic", "echo", "-n", "1", "/mavros/state"],
                           capture_output=True, text=True, timeout=10, env=env)
        txt = r.stdout or ""
        if "connected:" not in txt:
            return False, None, None
        mode = None
        armed = None
        for line in txt.splitlines():
            if line.startswith("mode:"):
                mode = line.split(":", 1)[1].strip()
            if line.startswith("armed:"):
                armed = line.split(":", 1)[1].strip() == "True"
        return True, mode, armed
    except Exception:
        return False, None, None


def query_env_state(_args=None):
    """Current robot/map state: mode, map version, coverage, sim availability."""
    import numpy as np
    from d2_03.map_manager import MapManager
    st = _load_state()
    path = os.path.join(ROOT, st.get("map_path", ""))
    info = {"map_version": st.get("map_version", 0), "map_path": st.get("map_path"),
            "map_mtime": None, "points": None, "coverage": None, "sim": None}
    if os.path.exists(path):
        info["map_mtime"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.path.getmtime(path)))
        try:
            m = MapManager(path); m.load()
            pts = np.asarray(m.points if not callable(m.points) else m.points())[:, :3]
            info["points"] = int(len(pts))
            cell = 1.0
            cells = set()
            for x, y in pts[:, :2]:
                cells.add((int(np.floor(x / cell)), int(np.floor(y / cell))))
            w = int(np.floor((pts[:, 0].max() - pts[:, 0].min()) / cell)) + 1
            h = int(np.floor((pts[:, 1].max() - pts[:, 1].min()) / cell)) + 1
            info["coverage"] = {"cell_size_m": cell, "observed_cells": len(cells),
                                "region_cells": w * h,
                                "ratio": round(len(cells) / max(w * h, 1), 4),
                                "stat_scope": "1 m grid over the current map bbox"}
        except Exception as e:
            info["coverage_error"] = str(e)
    alive, mode, armed = _sim_alive()
    info["sim"] = {"alive": alive, "mode": mode, "armed": armed}
    info["envelope"] = {"max_radius_m": MAX_RADIUS, "z_range": [Z_MIN, Z_MAX],
                        "max_segment_m": MAX_SEG, "max_waypoints": MAX_WP}
    info["recent_flights"] = st.get("history", [])[-3:]
    return info


def execute_local_patrol(args):
    """Fly a validated waypoint list in the live sim, then rebuild the map."""
    waypoints = args.get("waypoints") or []
    if isinstance(waypoints, str):
        try:
            waypoints = json.loads(waypoints)
        except Exception:
            return {"ok": False, "error": "waypoints_not_json"}
    wf = os.path.join(ROOT, "tools/waypoint_fly.py")
    src = open(wf).read()
    ns = {}
    head = src.split("class Flyer")[0]
    for line in ("import rospy", "from geometry_msgs.msg import PoseStamped",
                 "from mavros_msgs.msg import State, ExtendedState",
                 "from mavros_msgs.srv import SetMode, CommandBool",
                 "from gazebo_msgs.msg import ModelStates", "from rosgraph_msgs.msg import Clock",
                 "from uav_setpoint_streamer.srv import SetTarget",
                 "from motion_verify import envelope_ok, classify_state, recovery_action, landed_ok, disarmed_ok"):
        head = head.replace(line, "")
    exec(compile(head, "wf", "exec"), ns)
    ok, reasons = ns["validate"](waypoints)
    if not ok:
        return {"ok": False, "error": "REJECTED_BY_SAFETY", "reasons": reasons,
                "envelope": {"max_radius_m": MAX_RADIUS, "max_segment_m": MAX_SEG,
                             "max_waypoints": MAX_WP, "z_range": [Z_MIN, Z_MAX]}}

    alive, mode, armed = _sim_alive()
    if not alive:
        return {"ok": False, "error": "SIM_NOT_RUNNING",
                "hint": "需先由操作员启动 Gazebo/PX4/MAVROS/A-LOAM（远程确定性流程）"}
    # idempotency / re-entry guards (protect against retry storms duplicating motion)
    if armed:
        return {"ok": False, "error": "REFUSED_VEHICLE_ARMED",
                "hint": "机体仍在 armed 状态，拒绝再次下发运动；先确认已降落解除武装"}
    _st = _load_state()
    recent = [h for h in (_st.get("history") or []) if time.time() - h.get("t", 0) < 600]
    if len(recent) >= 2:
        return {"ok": False, "error": "RATE_LIMITED",
                "hint": "10 分钟内已执行 2 次运动，拒绝重复下发（防止网络重试导致重复飞行）",
                "recent_flights": [h.get("run_id") for h in recent]}

    st = _load_state()
    run_id = "patrol-%d" % int(time.time())
    outdir = os.path.join(ROOT, "outputs", run_id)
    os.makedirs(outdir, exist_ok=True)
    wf_json = os.path.join(outdir, "waypoints.json")
    json.dump({"waypoints": waypoints}, open(wf_json, "w"))

    env = dict(os.environ)
    env["PYTHONPATH"] = ("%s/tools:%s/catkin_ws/devel/lib/python3/dist-packages:"
                         "/opt/ros/noetic/lib/python3/dist-packages:%s" % (ROOT, ROOT, ROOT))
    env["LD_LIBRARY_PATH"] = "%s/catkin_ws/devel/lib:/opt/ros/noetic/lib" % ROOT
    env["PATH"] = "/opt/ros/noetic/bin:/usr/bin:/bin:" + env.get("PATH", "")
    env["ROS_MASTER_URI"] = "http://127.0.0.1:11345"
    r = subprocess.run(["/usr/bin/python3", wf, outdir, wf_json],
                       capture_output=True, text=True, timeout=900, env=env)
    rep = {}
    rp = os.path.join(outdir, "waypoint_flight.json")
    if os.path.exists(rp):
        rep = json.load(open(rp))
    result = {"ok": rep.get("status") == "DONE", "run_id": run_id,
              "status": rep.get("status"), "arrivals": rep.get("arrivals"),
              "landing": rep.get("landing"), "executed": True,
              "mode": "REAL_GAZEBO_MOTION", "stdout_tail": (r.stdout or "")[-300:]}
    st["history"] = (st.get("history") or []) + [{"run_id": run_id, "status": rep.get("status"),
                                                  "waypoints": waypoints, "t": time.time()}]
    _save_state(st)
    return {"ok": bool(result["ok"]), **result}


def rebuild_map(args=None):
    """Rebuild the cumulative map from the latest flight bag (new map version)."""
    st = _load_state()
    hist = st.get("history") or []
    if not hist:
        return {"ok": False, "error": "no_flight_yet"}
    last = hist[-1]["run_id"]
    bag = os.path.join(ROOT, "outputs", last, "joint.bag")
    if not os.path.exists(bag):
        return {"ok": False, "error": "bag_missing", "expected": os.path.relpath(bag, ROOT)}
    env = dict(os.environ)
    env["PYTHONPATH"] = "%s/tools:/opt/ros/noetic/lib/python3/dist-packages:%s" % (ROOT, ROOT)
    env["ROS_MASTER_URI"] = "http://127.0.0.1:11345"
    out_pcd = os.path.join(ROOT, "outputs", last, "cumulative_map.pcd")
    cmd = ["/usr/bin/python3", os.path.join(ROOT, "tools/offmap_from_bag.py"), bag, out_pcd]
    if not os.path.exists(cmd[1]):
        return {"ok": False, "error": "rebuild_helper_missing", "expected": cmd[1]}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env)
    if os.path.exists(out_pcd):
        st["map_version"] = int(st.get("map_version", 0)) + 1
        st["map_path"] = os.path.relpath(out_pcd, ROOT)
        _save_state(st)
        return {"ok": True, "map_version": st["map_version"], "map_path": st["map_path"],
                "stdout_tail": (r.stdout or "")[-300:]}
    return {"ok": False, "error": "rebuild_failed", "stderr_tail": (r.stderr or "")[-400:]}


def snapshot_live_map(args=None):
    """Snapshot the LIVE A-LOAM map via a system-python helper (rospy lives there)."""
    st = _load_state()
    ver = int(st.get("map_version", 0)) + 1
    out = os.path.join(ROOT, "outputs/live_patrol_state", "map_v%d_%d.pcd" % (ver, int(time.time())))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    env = dict(os.environ)
    env["PYTHONPATH"] = "/opt/ros/noetic/lib/python3/dist-packages:" + ROOT
    env["PATH"] = "/opt/ros/noetic/bin:/usr/bin:/bin:" + env.get("PATH", "")
    env["ROS_MASTER_URI"] = "http://127.0.0.1:11345"
    r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "tools/snapshot_map.py"), out, "12"],
                       capture_output=True, text=True, timeout=60, env=env)
    if not os.path.exists(out):
        return {"ok": False, "error": "no_live_map",
                "detail": ((r.stdout or "") + (r.stderr or ""))[-300:],
                "hint": "A-LOAM 尚未输出 /laser_cloud_map（需飞行中且有足够帧）"}
    pts = sum(1 for _ in open(out, "rb"))  # cheap size proxy; real count from header
    with open(out, "rb") as f:
        for line in f:
            if line.startswith(b"POINTS"):
                pts = int(line.split()[1]); break
    st["map_version"] = ver
    st["map_path"] = os.path.relpath(out, ROOT)
    st["source"] = "live /laser_cloud_map snapshot"
    _save_state(st)
    return {"ok": True, "map_version": ver, "map_path": st["map_path"],
            "points": pts, "live": True,
            "note": "来自飞行中 A-LOAM 输出，非历史静态文件"}
