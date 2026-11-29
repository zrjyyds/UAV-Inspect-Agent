#!/usr/bin/env python3
"""D2-03 offline end-to-end: plan -> simulated waypoint execution -> map update ->
coverage -> scan report.  OFFLINE SIMULATION ONLY (never a real flight claim)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from d2_03.motion_interface import SimMotionAdapter
from d2_03.waypoint_executor import WaypointTask, SimClock
from d2_03.map_manager import MapManager, map_dir_stats
from d2_03.coverage import GridCoverage, footprint_points


def load_plan(path):
    d = json.load(open(path))
    sel = d.get("selected") or d.get("candidates") or []
    wps = []
    for item in sel:
        pose = item.get("pose") if isinstance(item, dict) else item
        if not pose or len(pose) < 3:
            continue
        wps.append({"x": float(pose[0]), "y": float(pose[1]),
                    "z": float(pose[2]), "yaw": float(pose[3]) if len(pose) > 3 else 0.0})
    return d, wps


def main(plan_path, map_dir, out_path):
    plan, wps = load_plan(plan_path)
    clock = SimClock()
    motion = SimMotionAdapter(start=(wps[0]["x"], wps[0]["y"], wps[0]["z"], wps[0]["yaw"]) if wps else (0, 0, 0, 0),
                              speed=0.5, tol=0.10)
    task = WaypointTask(wps, tol=0.15, per_wp_timeout_s=60.0)
    result = task.run(motion, clock, dt=0.1)

    cov = GridCoverage(cell=1.0)
    map_stats = []
    if map_dir and os.path.isdir(map_dir):
        map_stats = map_dir_stats(map_dir, limit=3)
    for wp in wps:
        cov.observe(footprint_points(wp["x"], wp["y"], wp["z"], radius=2.0))

    report = {
        "kind": "OFFLINE_SIMULATED_EXECUTION",
        "disclaimer": "No real flight was performed. Simulated waypoint execution over an existing plan.",
        "plan_id": plan.get("plan_id"),
        "plan_version": plan.get("version"),
        "waypoints": len(wps),
        "task": {k: result[k] for k in ("total", "reached", "failed", "skipped", "aborted", "abort_reason")},
        "task_states": result["states"],
        "sim_time_s": round(clock.now(), 2),
        "final_pose": motion.feedback(),
        "map_samples": map_stats,
        "coverage": cov.report(),
    }
    with open(out_path, "w") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1)[:1500])
    return report


if __name__ == "__main__":
    base = "/opt/uav-inspect-agent"
    plan_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(base, "p3_gazebo_gt/capture05/plan.json")
    map_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(base, "pcd/G3_map_20261122T054557Z")
    out = sys.argv[3] if len(sys.argv) > 3 else os.path.join(base, "outputs/d2_03_offline_report.json")
    main(plan_path, map_dir, out)
