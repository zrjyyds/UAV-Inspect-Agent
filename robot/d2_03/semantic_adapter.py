"""Cumulative SLAM map -> ResPointNet++ semantic input adapter.

Model contract taken from the repository configs:
  cfgs/psnet5/respointnet2_dp_fi_df_fc1_max.yaml
    num_classes: 5, input_features_dim: 4, num_points: 15000, radius: 0.1
  cfgs/psnet12/... : same shape, num_classes 12
"""
import json
import math
import os
import random

CLASS_CONTRACT = {
    "psnet5": {"num_classes": 5, "features": ["x", "y", "z", "intensity"]},
    "psnet12": {"num_classes": 12, "features": ["x", "y", "z", "intensity"]},
}


def load_points(pcd_path):
    """Load xyz (+ optional intensity) from an ascii/binary PCD."""
    import struct
    with open(pcd_path, "rb") as f:
        header = {}
        while True:
            line = f.readline()
            if not line:
                raise ValueError("bad PCD header")
            s = line.decode("ascii", "ignore").strip()
            if not s or s.startswith("#"):
                continue
            p = s.split()
            header[p[0].upper()] = p[1:]
            if p[0].upper() == "DATA":
                break
        n = int(header["POINTS"][0])
        fields = [x.lower() for x in header["FIELDS"]]
        dtype = header["DATA"][0].lower()
        has_i = "intensity" in fields
        pts = []
        if dtype == "binary":
            nf = 4 if has_i else 3
            for _ in range(n):
                buf = f.read(nf * 4)
                if len(buf) < nf * 4:
                    break
                v = struct.unpack("<" + "f" * nf, buf)
                pts.append((v[0], v[1], v[2], v[3] if has_i else 0.0))
        else:
            for _ in range(n):
                line = f.readline()
                if not line:
                    break
                v = [float(x) for x in line.split()]
                if len(v) < 3:
                    continue
                pts.append((v[0], v[1], v[2], v[3] if len(v) > 3 else 0.0))
    return pts


def resample(points, num_points, seed=0):
    rng = random.Random(seed)
    if len(points) >= num_points:
        return rng.sample(points, num_points)
    out = list(points)
    while len(out) < num_points:
        out.append(points[rng.randrange(len(points))])
    return out


def normalize(pts):
    """Center on the centroid and scale so the largest extent maps to [-1, 1]."""
    n = float(len(pts))
    cx = sum(p[0] for p in pts) / n
    cy = sum(p[1] for p in pts) / n
    cz = sum(p[2] for p in pts) / n
    ext = max(max(abs(p[0] - cx) for p in pts), max(abs(p[1] - cy) for p in pts),
              max(abs(p[2] - cz) for p in pts), 1e-6)
    rows = [((q[0] - cx) / ext, (q[1] - cy) / ext, (q[2] - cz) / ext, q[3]) for q in pts]
    return rows, (cx, cy, cz, ext)


def build_input(pcd_path, preset="psnet5", num_points=None, seed=0):
    contract = CLASS_CONTRACT[preset]
    num_points = num_points or 15000
    pts = load_points(pcd_path)
    if not pts:
        raise ValueError("empty map")
    sample = resample(pts, num_points, seed)
    norm, frame = normalize(sample)
    return {
        "preset": preset,
        "num_classes": contract["num_classes"],
        "features": contract["features"],
        "num_points": num_points,
        "source_points": len(pts),
        "frame": {"cx": round(frame[0], 4), "cy": round(frame[1], 4),
                  "cz": round(frame[2], 4), "scale": round(frame[3], 4)},
        "rows": norm,
    }


def summarize(inp):
    rows = inp["rows"]
    xs = [r[0] for r in rows]; ys = [r[1] for r in rows]; zs = [r[2] for r in rows]
    it = [r[3] for r in rows]
    return {
        "preset": inp["preset"], "num_classes": inp["num_classes"],
        "features": inp["features"], "num_points": inp["num_points"],
        "source_points": inp["source_points"], "frame": inp["frame"],
        "xyz_min": [round(min(xs), 3), round(min(ys), 3), round(min(zs), 3)],
        "xyz_max": [round(max(xs), 3), round(max(ys), 3), round(max(zs), 3)],
        "intensity_range": [round(min(it), 3), round(max(it), 3)],
        "shape_ok": len(rows) == inp["num_points"] and all(len(r) == 4 for r in rows),
    }
