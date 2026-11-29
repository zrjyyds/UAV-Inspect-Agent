"""Cumulative SLAM map management: load PCD, statistics, save, merge."""
import json
import math
import os
import struct


def _read_pcd(path):
    """Minimal PCD reader supporting ascii and binary (no compression)."""
    with open(path, "rb") as f:
        header = {}
        while True:
            line = f.readline()
            if not line:
                raise ValueError("unexpected EOF in PCD header")
            s = line.decode("ascii", "ignore").strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            header[parts[0].upper()] = parts[1:]
            if parts[0].upper() == "DATA":
                break
        data_type = header["DATA"][0].lower()
        n = int(header["POINTS"][0]) if "POINTS" in header else int(header["WIDTH"][0])
        fields = header["FIELDS"]
        sizes = [int(x) for x in header["SIZE"]]
        counts = [int(x) for x in header.get("COUNT", ["1"] * len(fields))]
        is_bin = data_type == "binary"
        pts = []
        if is_bin:
            nfloat = sum(sizes[i] for i in range(len(fields))) // 4
            for _ in range(n):
                buf = f.read(nfloat * 4)
                if len(buf) < nfloat * 4:
                    break
                vals = struct.unpack("<" + "f" * nfloat, buf)
                idx = {fields[i]: i for i in range(len(fields))}
                pts.append((vals[idx["x"]], vals[idx["y"]], vals[idx.get("z", 0)]))
        else:
            for _ in range(n):
                line = f.readline()
                if not line:
                    break
                vals = line.split()
                if len(vals) < 3:
                    continue
                pts.append((float(vals[0]), float(vals[1]), float(vals[2])))
    return pts


class MapManager:
    def __init__(self, path):
        self.path = path
        self.points = []

    def load(self):
        self.points = _read_pcd(self.path)
        return self.points

    def stats(self):
        if not self.points:
            return {"n": 0}
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        zs = [p[2] for p in self.points]
        return {
            "n": len(self.points),
            "x": [round(min(xs), 3), round(max(xs), 3)],
            "y": [round(min(ys), 3), round(max(ys), 3)],
            "z": [round(min(zs), 3), round(max(zs), 3)],
            "extent": [round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3),
                       round(max(zs) - min(zs), 3)],
        }

    def save(self, out_json):
        s = self.stats()
        s["source"] = self.path
        with open(out_json, "w") as f:
            json.dump(s, f, indent=1)
        return s

    def merge(self, other_points):
        self.points.extend(other_points)
        return len(self.points)


def map_dir_stats(dirpath, limit=5):
    """Statistics for a directory of per-frame PCD files."""
    files = sorted(os.listdir(dirpath))[:limit]
    out = []
    for name in files:
        if not name.endswith(".pcd"):
            continue
        m = MapManager(os.path.join(dirpath, name))
        m.load()
        out.append({"file": name, **m.stats()})
    return out
