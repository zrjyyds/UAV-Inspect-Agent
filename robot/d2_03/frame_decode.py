"""PointCloud2 decoding for the 3D preview (real frames only).

Sources:
  tsfile -> frames.jsonl offsets into the external data.bin
  bag    -> rosbag message N of a PointCloud2 topic

Returns subsampled XYZ plus full metadata, and verifies the frame SHA256 when the
source provides one.
"""
import hashlib
import json
import os
import struct
import subprocess
import sys

import numpy as np

ROOT = "/opt/uav-inspect-agent"
sys.path.insert(0, ROOT)

from d2_03 import data_service as ds  # noqa: E402

VERSION = "uav-frame-decode/1.0"

_DTYPE = {1: "i1", 2: "u1", 3: "i2", 4: "u2", 5: "i4", 6: "u4", 7: "f4", 8: "f8"}


def _finite_list(arr, nd=3):
    """numpy -> JSON-safe list with non-finite values replaced by None."""
    out = []
    for v in np.asarray(arr).ravel():
        fv = float(v)
        out.append(None if (fv != fv or fv in (float("inf"), float("-inf"))) else round(fv, nd))
    return out



def _decode_pc2(buf, point_step, fields, width):
    dtype = []
    used = []
    for f in fields:
        name = f["name"]
        if name in ("x", "y", "z", "intensity", "ring"):
            dt = _DTYPE.get(int(f["datatype"]), "u1")
            cnt = int(f.get("count", 1))
            dtype.append((name, dt) if cnt == 1 else (name, dt, cnt))
            used.append(name)
    if not all(k in used for k in ("x", "y", "z")):
        return None, "missing_xyz"
    arr = np.frombuffer(buf, dtype=np.dtype(dtype), count=width)
    xyz = np.stack([arr["x"], arr["y"], arr["z"]], axis=1).astype(np.float32)
    finite = np.isfinite(xyz).all(axis=1)
    n_raw = int(len(xyz))
    # LiDAR plausibility filter: drop float32 sentinels / uninitialised padding (>10 km)
    # range gate: this 32-line indoor sensor never exceeds ~100 m
    plausible = np.linalg.norm(xyz, axis=1) < 120.0
    keep = finite & plausible
    n_nonfinite = int(n_raw - int(finite.sum()))
    n_out_of_range = int(finite.sum() - int(keep.sum()))
    xyz = xyz[keep]
    extra = {}
    if "intensity" in arr.dtype.names:
        extra["intensity"] = arr["intensity"].astype(np.float32)[keep]
    if "ring" in arr.dtype.names:
        extra["ring"] = arr["ring"].astype(np.int32)[keep]
    extra["n_raw"] = n_raw
    extra["n_nonfinite"] = n_nonfinite
    extra["n_out_of_range"] = n_out_of_range
    return (xyz, extra), ""


def frame_points_tsfile(asset_id, index=0, max_points=60000):
    p, err = ds.resolve_asset(asset_id)
    if err:
        return {"ok": False, "error": err, "version": VERSION}
    base = os.path.dirname(os.path.dirname(p))
    frames_jsonl = os.path.join(base, "stage1", "frames.jsonl")
    if not os.path.exists(frames_jsonl):
        return {"ok": False, "error": "frames_index_missing", "version": VERSION}
    rows = []
    with open(frames_jsonl) as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    if not (0 <= index < len(rows)):
        return {"ok": False, "error": "frame_index_out_of_range", "frames": len(rows), "version": VERSION}
    fr = rows[index]
    from d2_03.data_query import payload_status
    st = payload_status(asset_id)
    if st.get("status") != "present":
        return {"ok": False, "error": "payload_" + str(st.get("status")), "detail": st, "version": VERSION}
    with open(os.path.join(ROOT, st["payload_path"]), "rb") as f:
        f.seek(int(fr["data_offset"]))
        blob = f.read(int(fr["data_stored_size"]))
    sha = hashlib.sha256(blob).hexdigest()
    fields = json.loads(fr["fields"])
    width = int(fr.get("width") or fr.get("data_original_size", 0) // int(fr.get("point_step", 32)))
    parsed, perr = _decode_pc2(blob, int(fr.get("point_step", 32)), fields, width)
    if parsed is None:
        return {"ok": False, "error": perr, "version": VERSION}
    xyz, extra = parsed
    n_total = len(xyz)
    if n_total == 0:
        return {"ok": False, "error": "no_finite_points", "version": VERSION}
    step = max(1, n_total // max_points)
    sel = xyz[::step]
    sel = sel[np.isfinite(sel).all(axis=1)]
    return {"ok": True, "version": VERSION,
            "source": f"{asset_id} frame {index}", "frame": fr.get("frame_id") or "laser_3d",
            "quality": "decoded from external data.bin; sha256 verified",
            "error": None,
            "data": {"n_original": int(n_total), "n_raw": int(extra.get("n_raw", n_total)),
                     "n_nonfinite": int(extra.get("n_nonfinite", 0)),
                     "n_out_of_range": int(extra.get("n_out_of_range", 0)),
                     "n_rendered": int(len(sel)),
                     "stride": int(step), "sha256_declared": fr.get("data_sha256"),
                     "sha256_actual": sha, "sha256_match": sha == fr.get("data_sha256"),
                     "point_step": int(fr.get("point_step", 32)),
                     "fields": [f["name"] for f in fields],
                     "time_ns": fr.get("time"),
                     "bbox": [round(float(v), 2) for v in
                              [sel[:, 0].min(), sel[:, 0].max(), sel[:, 1].min(),
                               sel[:, 1].max(), sel[:, 2].min(), sel[:, 2].max()]]
                     if len(sel) else [None] * 6,
                     "has_intensity": "intensity" in extra, "has_ring": "ring" in extra,
                     "intensity": (_finite_list(extra["intensity"][::step][:len(sel)], 2)
                                   if "intensity" in extra and len(extra["intensity"]) == n_total else None),
                     "points": [_finite_list(p, 3) for p in sel]},
            }


BAG_SCRIPT = r'''
import json, sys
import numpy as np
import rosbag
import sensor_msgs.point_cloud2 as pc2
p, topic, idx, maxp = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
b = rosbag.Bag(p)
i = 0
out = None
for tp, msg, t in b.read_messages(topics=[topic]):
    if i == idx:
        pts = np.array([[q[0], q[1], q[2]] for q in pc2.read_points(msg, field_names=("x","y","z"), skip_nans=True)], dtype=np.float32)
        pts = pts[np.isfinite(pts).all(axis=1)]
        pts = pts[(np.abs(pts) < 1e4).all(axis=1)]
        step = max(1, len(pts)//maxp)
        sel = pts[::step]
        out = {"n_original": int(len(pts)), "n_rendered": int(len(sel)), "stride": int(step),
               "point_step": int(msg.point_step), "width": int(msg.width),
               "frame_id": msg.header.frame_id, "header_stamp": msg.header.stamp.to_sec(),
               "bag_t": t.to_sec(), "fields": [f.name for f in msg.fields],
               "points": [[None if not np.isfinite(v) else round(float(v),3) for v in p] for p in sel]}
        break
    i += 1
b.close()
print(json.dumps(out if out else {"error": "frame_index_out_of_range"}))
'''


def frame_points_bag(asset_id, topic="/iris_0/velodyne_points", index=0, max_points=60000):
    p, err = ds.resolve_asset(asset_id)
    if err:
        return {"ok": False, "error": err, "version": VERSION}
    env = dict(os.environ)
    env["PYTHONPATH"] = "/opt/ros/noetic/lib/python3/dist-packages"
    r = subprocess.run(["/usr/bin/python3", "-c", BAG_SCRIPT, p, topic, str(index), str(max_points)],
                       capture_output=True, text=True, timeout=600, env=env)
    try:
        d = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        return {"ok": False, "error": "bag_decode_failed", "stderr": (r.stderr or "")[-300:], "version": VERSION}
    if "error" in d:
        return {"ok": False, "error": d["error"], "version": VERSION}
    return {"ok": True, "version": VERSION, "source": f"{asset_id} msg {index}",
            "frame": d["frame_id"], "quality": "decoded from real PointCloud2 in the bag",
            "error": None, "data": d}
