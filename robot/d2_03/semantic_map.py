"""Semantic 3D map: storage, class/region queries, instance lookup.

Label sources are kept explicitly separate:
  prediction  - model output
  reference   - independent GT (never fed to the model)
  instance    - device instance ids (independent of semantic class)
"""
import json
import os

import numpy as np

UNKNOWN = -1


class SemanticMap:
    def __init__(self, points=None, labels=None, confidence=None, instances=None,
                 source="unknown", class_names=None):
        self.points = np.asarray(points if points is not None else [], dtype=np.float64).reshape(-1, 3)
        n = len(self.points)
        self.labels = np.asarray(labels if labels is not None else [UNKNOWN] * n, dtype=np.int32)
        self.confidence = np.asarray(confidence if confidence is not None else [0.0] * n, dtype=np.float32)
        self.instances = np.asarray(instances if instances is not None else [-1] * n, dtype=np.int32)
        self.source = source
        self.class_names = class_names or {}
        if len(self.labels) != n or len(self.confidence) != n or len(self.instances) != n:
            raise ValueError("attribute length mismatch")

    # ---------- persistence ----------
    def save(self, path):
        np.savez_compressed(path,
                            points=self.points, labels=self.labels,
                            confidence=self.confidence, instances=self.instances)
        meta = {"source": self.source, "n": int(len(self.points)),
                "class_names": self.class_names}
        with open(path + ".json", "w") as f:
            json.dump(meta, f, indent=1)
        return path + ".npz"

    @classmethod
    def load(cls, path):
        npz = np.load(path, allow_pickle=False)
        meta = {}
        if os.path.exists(path + ".json"):
            meta = json.load(open(path + ".json"))
        return cls(points=npz["points"], labels=npz["labels"],
                   confidence=npz["confidence"], instances=npz["instances"],
                   source=meta.get("source", "unknown"),
                   class_names=meta.get("class_names", {}))

    # ---------- queries ----------
    def count(self, exclude_unknown=True):
        if exclude_unknown:
            return int(np.sum(self.labels != UNKNOWN))
        return int(len(self.labels))

    def class_stats(self, exclude_unknown=True):
        out = {}
        for lab in np.unique(self.labels):
            if exclude_unknown and lab == UNKNOWN:
                continue
            n = int(np.sum(self.labels == lab))
            out[int(lab)] = {"count": n,
                             "ratio": round(n / max(self.count(exclude_unknown=False), 1), 4),
                             "name": self.class_names.get(int(lab), str(int(lab)))}
        return out

    def filter_class(self, cls):
        return self.labels == int(cls)

    def filter_region(self, xmin, xmax, ymin, ymax, zmin=-1e9, zmax=1e9):
        p = self.points
        return ((p[:, 0] >= xmin) & (p[:, 0] <= xmax) &
                (p[:, 1] >= ymin) & (p[:, 1] <= ymax) &
                (p[:, 2] >= zmin) & (p[:, 2] <= zmax))

    def filter_confidence(self, min_conf):
        return self.confidence >= float(min_conf)

    def region_query(self, region, cls=None, min_conf=None):
        m = self.filter_region(*region)
        if cls is not None:
            m &= self.filter_class(cls)
        if min_conf is not None:
            m &= self.filter_confidence(min_conf)
        return {"count": int(np.sum(m)),
                "points": self.points[m],
                "labels": self.labels[m],
                "confidence": self.confidence[m]}

    def instance_bbox(self, instance_id):
        m = self.instances == int(instance_id)
        if not np.any(m):
            return None
        p = self.points[m]
        return {"instance_id": int(instance_id), "count": int(np.sum(m)),
                "min": p.min(axis=0).round(3).tolist(),
                "max": p.max(axis=0).round(3).tolist(),
                "center": p.mean(axis=0).round(3).tolist()}

    def instance_ids(self):
        return [int(i) for i in np.unique(self.instances) if i >= 0]

    # ---------- agent-facing summary ----------
    def describe(self):
        p = self.points
        return {
            "source": self.source,
            "points": int(len(p)),
            "labelled": self.count(),
            "unknown_ratio": round(1.0 - self.count() / max(len(p), 1), 4),
            "bbox_min": p.min(axis=0).round(2).tolist() if len(p) else None,
            "bbox_max": p.max(axis=0).round(2).tolist() if len(p) else None,
            "classes": self.class_stats(),
            "instances": len(self.instance_ids()),
        }

    def save_json_summary(self, path):
        json.dump(self.describe(), open(path, "w"), indent=1)
        return path
