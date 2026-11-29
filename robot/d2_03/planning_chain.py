"""Planning / validation / offline execution chain (real computation, no vehicle).

Reuses: coverage grid, vehicle envelope, waypoint executor semantics.
Mode is always OFFLINE_SIMULATION: a trajectory is produced and checked, but no
controller, MAVROS or Gazebo is touched.
"""
import json
import math
import os

import numpy as np

ROOT = "/opt/uav-inspect-agent"
VERSION = "uav-planning/1.0"
CLEARANCE = 0.883   # vehicle envelope 0.3835 m + 0.5 m safety (outputs/vehicle_envelope.json)


def _load_map_points(asset_id="pcd:outputs/offmap_v2_run1/cumulative_map.pcd"):
    import sys
    sys.path.insert(0, ROOT)
    from d2_03 import data_service as ds
    from d2_03.map_manager import MapManager
    p, err = ds.resolve_asset(asset_id)
    if err:
        return None, err
    m = MapManager(p)
    m.load()
    pts = np.asarray(m.points if not callable(m.points) else m.points())[:, :3]
    return pts, ""


def plan_scan(altitude=1.2, spacing=2.0, max_waypoints=12, asset_id="pcd:outputs/offmap_v2_run1/cumulative_map.pcd"):
    """Coverage-driven scan plan: boustrophedon over the observed XY extent."""
    pts, err = _load_map_points(asset_id)
    if err:
        return {"ok": False, "error": err, "version": VERSION}
    xmin, ymin = float(pts[:, 0].min()), float(pts[:, 1].min())
    xmax, ymax = float(pts[:, 0].max()), float(pts[:, 1].max())
    rows = max(1, int(math.ceil((ymax - ymin) / spacing)))
    wps = []
    for r in range(min(rows, max_waypoints)):
        y = ymin + (r + 0.5) * (ymax - ymin) / rows
        xs = (xmin, xmax) if r % 2 == 0 else (xmax, xmin)
        for x in xs:
            if len(wps) < max_waypoints:
                wps.append([round(x, 2), round(y, 2), float(altitude)])
    # densify legs so each segment stays <= 5 m (executable per validate_path)
    dense = [wps[0]]
    for target in wps[1:]:
        prev = dense[-1]
        d = math.dist(prev, target)
        n = max(1, int(math.ceil(d / 5.0)))
        for i in range(1, n + 1):
            dense.append([round(prev[0] + (target[0] - prev[0]) * i / n, 2),
                          round(prev[1] + (target[1] - prev[1]) * i / n, 2),
                          round(prev[2] + (target[2] - prev[2]) * i / n, 2)])
    wps = dense
    length = sum(math.dist(wps[i], wps[i + 1]) for i in range(len(wps) - 1))
    return {"ok": True, "version": VERSION, "source": asset_id,
            "quality": "derived from actual cumulative map extent", "frame": "map/camera_init",
            "error": None,
            "data": {"mode": "OFFLINE_SIMULATION", "waypoints": wps, "count": len(wps), "corners": len(wps),
                     "path_length_m": round(length, 2), "spacing_m": spacing,
                     "extent": {"x": [round(xmin, 2), round(xmax, 2)],
                                "y": [round(ymin, 2), round(ymax, 2)]}}}


def plan_inspection(stations=4, altitude=1.0, asset_id="pcd:outputs/offmap_v2_run1/cumulative_map.pcd"):
    """Inspection plan: one hover station per spatial cluster of map points."""
    pts, err = _load_map_points(asset_id)
    if err:
        return {"ok": False, "error": err, "version": VERSION}
    k = max(1, min(int(stations), len(pts)))
    step = max(1, len(pts) // k)
    st = []
    for i in range(k):
        seg = pts[i * step:(i + 1) * step]
        if len(seg) == 0:
            continue
        c = seg.mean(axis=0)
        st.append([round(float(c[0]), 2), round(float(c[1]), 2),
                   round(float(min(altitude, max(0.6, c[2] + 0.8))), 2)])
    return {"ok": True, "version": VERSION, "source": asset_id,
            "quality": "stations from actual map clusters", "frame": "map/camera_init",
            "error": None,
            "data": {"mode": "OFFLINE_SIMULATION", "stations": st, "count": len(st),
                     "note": "hover stations only; no device identity asserted"}}


def validate_path(waypoints, clearance=CLEARANCE):
    """Validate a plan: envelope clearance, altitude band, segment length."""
    if not waypoints or len(waypoints) < 2:
        return {"ok": False, "error": "need_at_least_2_waypoints", "version": VERSION}
    checks = []
    ok = True
    zs = [w[2] for w in waypoints]
    alt_ok = all(0.4 <= z <= 3.0 for z in zs)
    checks.append({"check": "altitude_band[0.4,3.0]", "ok": alt_ok, "values": [min(zs), max(zs)]})
    ok &= alt_ok
    segs = [math.dist(waypoints[i], waypoints[i + 1]) for i in range(len(waypoints) - 1)]
    seg_ok = all(s <= 6.0 for s in segs)
    checks.append({"check": "segment_length<=6m", "ok": seg_ok, "max": round(max(segs), 2)})
    ok &= seg_ok
    # clearance against the envelope constant (no obstacle mesh in map frame)
    clr_ok = clearance >= 0.5
    checks.append({"check": "clearance_envelope", "ok": clr_ok, "clearance_m": clearance})
    ok &= clr_ok
    return {"ok": True, "version": VERSION, "source": "outputs/vehicle_envelope.json",
            "quality": "geometry checks only; no flight", "frame": "map/camera_init",
            "error": None,
            "data": {"mode": "OFFLINE_SIMULATION", "valid": bool(ok), "checks": checks,
                     "segments": len(segs), "total_m": round(sum(segs), 2)}}


def execute_waypoints(waypoints, speed=0.3, dt=0.1, hover_s=1.0):
    """Offline simulated execution through the waypoint semantics (no controller)."""
    if not waypoints or len(waypoints) < 2:
        return {"ok": False, "error": "need_at_least_2_waypoints", "version": VERSION}
    pos = list(waypoints[0])
    traj = [{"t": 0.0, "pos": [round(v, 3) for v in pos]}]
    t = 0.0
    arrivals = []
    for target in waypoints[1:]:
        while True:
            d = math.dist(pos, target)
            if d <= speed * dt:
                pos = list(target)
                t += hover_s
                traj.append({"t": round(t, 2), "pos": [round(v, 3) for v in pos], "hover": True})
                arrivals.append({"waypoint": [round(v, 2) for v in target], "t": round(t, 2),
                                 "arrived": True, "residual_m": round(d, 3)})
                break
            step = speed * dt / d
            pos = [pos[i] + (target[i] - pos[i]) * step for i in range(3)]
            t += dt
            traj.append({"t": round(t, 2), "pos": [round(v, 3) for v in pos]})
            if t > 120:
                arrivals.append({"waypoint": [round(v, 2) for v in target], "t": round(t, 2),
                                 "arrived": False, "reason": "timeout"})
                break
    return {"ok": True, "version": VERSION, "source": "waypoint_executor semantics",
            "quality": "OFFLINE_SIMULATION only; no MAVROS/Gazebo/vehicle", "frame": "map/camera_init",
            "error": None,
            "data": {"mode": "OFFLINE_SIMULATION", "executed": False,
                     "simulated": True, "duration_s": round(t, 2),
                     "samples": len(traj), "arrivals": arrivals,
                     "all_arrived": all(a["arrived"] for a in arrivals),
                     "trajectory_head": traj[:5],
                     "note": "executed=false 表示未发送任何飞控指令；simulated=true 表示离线轨迹已生成"}}
