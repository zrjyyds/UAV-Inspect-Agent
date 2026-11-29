#!/usr/bin/env python3
"""GT vs SLAM spatio-temporal calibration from a single joint bag.

All streams come from one bag, so bag record time is the common clock:
  /gazebo/model_states   -> GT pose (no header; record time only, never invented)
  /mavros/local_position/pose -> local pose (header + record time)
  /laser_odom_to_init    -> A-LOAM odometry (header + record time)
  /clock                 -> sim clock (record time)

Outputs: pairing counts, per-pair residuals, best rigid transform (yaw+translation),
time offset estimate and observability notes.
"""
import argparse
import json
import math
import os
import sys

import numpy as np

ROOT = "/opt/uav-inspect-agent"


def load(path):
    import rosbag
    gt, slam, mav, clk = [], [], [], []
    b = rosbag.Bag(path)
    for topic, msg, t in b.read_messages(topics=["/gazebo/model_states", "/laser_odom_to_init",
                                                 "/mavros/local_position/pose", "/clock"]):
        tt = t.to_sec()
        if topic == "/gazebo/model_states":
            for i, n in enumerate(msg.name):
                if n == "iris":
                    p = msg.pose[i].position
                    gt.append((tt, p.x, p.y, p.z))
                    break
        elif topic == "/laser_odom_to_init":
            p = msg.pose.pose.position
            slam.append((tt, p.x, p.y, p.z, msg.header.stamp.to_sec()))
        elif topic == "/mavros/local_position/pose":
            p = msg.pose.position
            mav.append((tt, p.x, p.y, p.z, msg.header.stamp.to_sec()))
        else:
            clk.append((tt, msg.clock.to_sec()))
    b.close()
    return np.array(gt), np.array(slam), np.array(mav), np.array(clk)


def pair(a, b, tol=0.05):
    """Nearest-neighbour pairing on bag record time (no tolerance inflation)."""
    if len(a) == 0 or len(b) == 0:
        return []
    out = []
    j = 0
    for row in a:
        while j + 1 < len(b) and abs(b[j + 1][0] - row[0]) <= abs(b[j][0] - row[0]):
            j += 1
        dt = abs(b[j][0] - row[0])
        if dt <= tol:
            out.append((row, b[j], dt))
    return out


def best_yaw_translation(A, B):
    """Rigid 2D transform (yaw + translation) minimizing |R*A + t - B|."""
    Ac, Bc = A - A.mean(axis=0), B - B.mean(axis=0)
    H = Ac.T @ Bc
    U, S, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0:
        Vt[-1] *= -1
        R = Vt.T @ U.T
    t = B.mean(axis=0) - R @ A.mean(axis=0)
    resid = np.linalg.norm((R @ A.T).T + t - B, axis=1)
    yaw = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    return R, t, yaw, resid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bags", nargs="+")
    ap.add_argument("--out", default=os.path.join(ROOT, "outputs/gt_slam_calibration.json"))
    args = ap.parse_args()

    report = {"bags": [], "note": "GT(no header) 使用 bag 记录时间；SLAM/MAVROS 同时给出 header 与记录时间"}
    for bag in args.bags:
        name = os.path.basename(os.path.dirname(bag))
        gt, slam, mav, clk = load(bag)
        rec = {"bag": os.path.relpath(bag, ROOT), "name": name,
               "counts": {"gt": len(gt), "slam": len(slam), "mavros": len(mav), "clock": len(clk)}}
        ps = pair(gt, slam)
        pm = pair(gt, mav)
        rec["pairs_gt_slam"] = len(ps)
        rec["pairs_gt_mavros"] = len(pm)
        if ps:
            dts = np.array([p[2] for p in ps])
            rec["time_offset_gt_slam_s"] = {"median": float(np.median(dts)),
                                            "p95": float(np.percentile(dts, 95)),
                                            "max": float(dts.max())}
            A = np.array([[p[0][1], p[0][2]] for p in ps])   # GT xy
            B = np.array([[p[1][1], p[1][2]] for p in ps])   # SLAM xy
            R, t, yaw, resid = best_yaw_translation(A, B)
            rec["gt_to_slam"] = {"yaw_deg": round(yaw, 3),
                                 "translation": [round(float(v), 4) for v in t],
                                 "residual_m": {"mean": round(float(resid.mean()), 4),
                                                "p95": round(float(np.percentile(resid, 95)), 4),
                                                "max": round(float(resid.max()), 4)}}
            span_x = float(np.ptp(A[:, 0])); span_y = float(np.ptp(A[:, 1]))
            rec["observability"] = {
                "gt_xy_span_m": [round(span_x, 3), round(span_y, 3)],
                "yaw_observable": bool(span_x > 0.3 or span_y > 0.3),
                "translation_observable": bool(span_x > 0.05 or span_y > 0.05),
                "z_transform": "not estimated (short vertical span; needs known extrinsics)",
            }
        if pm:
            dts = np.array([p[2] for p in pm])
            rec["time_offset_gt_mavros_s"] = {"median": float(np.median(dts)),
                                              "p95": float(np.percentile(dts, 95))}
        if len(clk):
            rec["clock"] = {"first": float(clk[0][1]), "last": float(clk[-1][1]),
                            "sim_span_s": round(float(clk[-1][1] - clk[0][1]), 3)}
            if len(slam):
                rec["slam_minus_clock_s"] = round(float(slam[0][0] - clk[0][0]), 3)
        report["bags"].append(rec)
    json.dump(report, open(args.out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(report, indent=1, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
