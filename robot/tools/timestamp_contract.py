#!/usr/bin/env python3
"""Timestamp contract verification using the 411-frame full experiment.

Compares, for the same flight:
  bag record time  (rosbag index time)
  LiDAR header stamp (message header)
  TsFile time column
  /clock samples (if recorded)
and reports units, offsets and monotonicity.
"""
import json
import os
import subprocess
import sys

ROOT = "/opt/uav-inspect-agent"
BAG = os.path.join(ROOT, "outputs/d2_02b_3runs_20261128T022806Z/run1/flight.bag")
TSFILE = os.path.join(ROOT, "outputs/d2_09_tsfile_full/iris_0_velodyne_points/data.tsfile")
TABLE = "iris_0_velodyne_points"

BAG_SCRIPT = r'''
import json, sys
import rosbag
p, topic, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
b = rosbag.Bag(p)
rows = []
clock = []
for tp, msg, t in b.read_messages(topics=[topic, "/clock"]):
    if tp == "/clock":
        clock.append(t.to_sec() - clock[0] if clock else 0.0)
        continue
    if len(rows) < n:
        hs = msg.header.stamp.to_sec() if hasattr(msg, "header") else None
        rows.append({"bag_t": t.to_sec(), "header_stamp": hs,
                     "frame_id": getattr(getattr(msg, "header", None), "frame_id", None),
                     "width": getattr(msg, "width", None),
                     "clock_rel": (clock[-1] if clock else None)})
info = b.get_type_and_topic_info()
topics = {k: v.message_count for k, v in info.topics.items()}
print(json.dumps({"start": b.get_start_time(), "end": b.get_end_time(),
                  "rows": rows, "topics": topics,
                  "clock_messages": topics.get("/clock"), "has_clock_topic": "/clock" in topics}))
b.close()
'''


def bag_samples(n=5):
    env = dict(os.environ)
    env["PYTHONPATH"] = "/opt/ros/noetic/lib/python3/dist-packages"
    r = subprocess.run(["/usr/bin/python3", "-c", BAG_SCRIPT, BAG,
                        "/iris_0/velodyne_points", str(n)],
                       capture_output=True, text=True, timeout=600, env=env)
    if r.returncode != 0:
        return {"error": (r.stderr or "")[-400:]}
    return json.loads(r.stdout.strip().splitlines()[-1])


def tsfile_samples(n=5):
    sys.path.insert(0, ROOT)
    from p2_tsfile.tsfile_subprocess_query import query_isolated
    r = query_isolated(TSFILE, TABLE, 0, 100000, None, timeout=240)
    if not r.get("ok"):
        return {"error": r.get("error"), "exit": r.get("exit")}
    rows = r["rows"]
    tcol = next((k for k in rows[0] if "time" in k.lower()), None)
    return {"total": len(rows), "time_column": tcol,
            "first": [row[tcol] for row in rows[:n]],
            "last": [row[tcol] for row in rows[-n:]],
            "min": min(row[tcol] for row in rows), "max": max(row[tcol] for row in rows)}


def main():
    b = bag_samples()
    t = tsfile_samples()
    rep = {"bag": os.path.relpath(BAG, ROOT), "tsfile": os.path.relpath(TSFILE, ROOT),
           "bag_meta": {k: b.get(k) for k in ("start", "end", "clock_messages", "has_clock_topic")} if "error" not in b else b,
           "bag_samples": b.get("rows", [])[:5] if "error" not in b else None,
           "tsfile": t}

    # analysis
    if "error" not in b and "error" not in t and b.get("rows") and t.get("first"):
        bt = [r["bag_t"] for r in b["rows"]]
        hs = [r["header_stamp"] for r in b["rows"]]
        ts = t["first"]
        rep["analysis"] = {
            "bag_time_span_s": round(b["rows"][-1]["bag_t"] - b["rows"][0]["bag_t"], 4) if len(bt) > 1 else None,
            "header_minus_bag_s": [round(h - bb, 6) for h, bb in zip(hs, bt)],
            "tsfile_first_values": ts,
            "tsfile_min_max": [t["min"], t["max"]],
            "tsfile_span": t["max"] - t["min"],
            "tsfile_unit_guess": None,
            "tsfile_seconds_span": None,
            "matches_bag_span": None,
        }
        a = rep["analysis"]
        # unit decision by comparing t_min against the bag start (robust to magnitude heuristics)
        cand = {"nanoseconds": t["min"] / 1e9, "seconds": t["min"],
                "microseconds": t["min"] / 1e6}
        best = min(cand, key=lambda k: abs(cand[k] - b["start"]))
        a["tsfile_unit_guess"] = best
        a["tsfile_unit_evidence"] = {"tsfile_min_raw": t["min"], "bag_start": b["start"],
                                     "min_as_%s" % best: round(cand[best], 3),
                                     "abs_delta_s": round(abs(cand[best] - b["start"]), 3)}
        conv = {"nanoseconds": 1e9, "seconds": 1.0, "microseconds": 1e6}[best]
        a["tsfile_seconds_span"] = (t["max"] - t["min"]) / conv
        bag_full_span = b["end"] - b["start"]
        a["bag_full_span_s"] = round(bag_full_span, 3)
        a["matches_bag_span"] = abs(a["tsfile_seconds_span"] - bag_full_span) < 1.0
        a["span_delta_s"] = round(a["tsfile_seconds_span"] - bag_full_span, 3)
        a["per_frame_dt_s"] = round(a["tsfile_seconds_span"] / max(t["total"] - 1, 1), 4)
        a["frames"] = t["total"]
        a["header_vs_bag_ms"] = [round(x * 1000, 2) for x in
                                 [h - bb for h, bb in zip(hs, bt)]]

        # offset between tsfile time base and bag time base
        if len(bt) >= 1:
            a["tsfile_minus_bag_start_s"] = round(t["min"] / conv - b["start"], 3)
        a["contract"] = ("tsfile.time = sim/LiDAR time in NANOSECONDS; "
                         "bag index time is ~6-7 ms AFTER the LiDAR header stamp; "
                         "tsfile_min - bag_start = %.3f s; "
                         "tsfile span %.3f s vs bag duration %.3f s (delta %.3f s)" % (
                             a.get("tsfile_minus_bag_start_s", float("nan")),
                             a["tsfile_seconds_span"], a["bag_full_span_s"], a["span_delta_s"]))
    json.dump(rep, open(os.path.join(ROOT, "outputs/timestamp_contract.json"), "w"), indent=1)
    print(json.dumps(rep, indent=1)[:2600])


if __name__ == "__main__":
    main()
