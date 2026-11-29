"""Agent environment tools (first batch).

Every tool returns a uniform envelope:
  {tool, status, source, frame, version, quality, data|error}

Model-prediction tools refuse with MODEL_NOT_QUALIFIED while the inspection
model has not passed quality acceptance; reference (auto-labelled) data can be
queried but is always flagged as REFERENCE_LABEL, never as prediction.
"""
import json
import os

import numpy as np

VERSION = "uav-agent-tools/1.0"
MODEL_QUALITY = "MODEL_NOT_QUALIFIED"   # default for unknown models
MODEL_REGISTRY = {
    # in-domain eval done on 55 holdout scenes; class mapping + app-domain eval NOT done
    "inspection_ckpt": {
        "state": "DOMAIN_UNVERIFIED_PREDICTION",
        "in_domain": {"holdout_mIoU": 0.8265, "holdout_OA": 0.9549, "holdout_scenes": 55,
                      "status": "PASS"},
        "class_mapping": {"status": "CLASS_MAPPING_UNVERIFIED",
                          "detail": "0..4 与巡检类别名的映射未核验"},
        "app_domain": {"status": "APP_DOMAIN_UNVERIFIED",
                       "detail": "无人机自采地图无参考标签（坐标未标定），应用域精度未评价"},
    },
}


def _envelope(tool, status, data=None, error=None, source="", frame="", quality=""):
    return {"tool": tool, "status": status, "source": source, "frame": frame,
            "version": VERSION, "quality": quality, "data": data, "error": error}


def query_sensor_data(bag_path=None, topic=None, limit=5):
    """Query raw sensor frames from a TsFile (subprocess-isolated native read)."""
    import sys
    sys.path.insert(0, "/opt/uav-inspect-agent")
    from p2_tsfile.tsfile_subprocess_query import query_isolated
    if not bag_path or not os.path.isdir(bag_path):
        return _envelope("query_sensor_data", "ERROR", error="tsfile_dir_missing",
                         source=str(bag_path))
    table = topic or "iris_0_velodyne_points"
    ts = os.path.join(bag_path, table, "data.tsfile")
    r = query_isolated(ts, table, 0, limit)
    if not r.get("ok"):
        return _envelope("query_sensor_data", "ERROR", error=r.get("error"),
                         source=ts, quality=f"child_exit={r.get('exit')}")
    return _envelope("query_sensor_data", "OK",
                     data={"rows": r["rows"], "n": len(r["rows"])},
                     source=ts, frame="sensor_msgs/PointCloud2",
                     quality="raw frames; native reader isolated in child process")


def query_map_region(points, region, class_labels=None, label=None, max_points=200):
    """Spatial query over a raw/inspection point set."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    xmin, xmax, ymin, ymax, zmin, zmax = region
    m = ((pts[:, 0] >= xmin) & (pts[:, 0] <= xmax) &
         (pts[:, 1] >= ymin) & (pts[:, 1] <= ymax) &
         (pts[:, 2] >= zmin) & (pts[:, 2] <= zmax))
    if class_labels is not None and label is not None:
        m &= (np.asarray(class_labels) == int(label))
    sel = pts[m]
    return _envelope("query_map_region", "OK",
                     data={"count": int(len(sel)),
                           "sample": sel[:max_points].round(3).tolist()},
                     source="in-memory map", frame="map/camera_init",
                     quality="geometry only; no semantic claim")


def query_coverage(coverage_report):
    """Return a coverage summary produced by d2_03.coverage.GridCoverage."""
    if not coverage_report:
        return _envelope("query_coverage", "ERROR", error="no_coverage_report")
    return _envelope("query_coverage", "OK", data=coverage_report,
                     source="d2_03.coverage.GridCoverage", frame="map/camera_init",
                     quality="2D grid coverage; not 3D surface coverage")


def query_semantic_map(npz_path, cls=None, min_conf=None, region=None,
                       source_kind="REFERENCE_LABEL", model_id=None):
    """Query a semantic map. Prediction sources are refused while unqualified."""
    import sys
    sys.path.insert(0, "/opt/uav-inspect-agent")
    from d2_03.semantic_map import SemanticMap
    quality_extra = {}
    if source_kind == "MODEL_PREDICTION":
        reg = MODEL_REGISTRY.get(model_id or "")
        if not reg:
            return _envelope("query_semantic_map", "REFUSED",
                             error="MODEL_NOT_QUALIFIED",
                             source=npz_path, quality=MODEL_QUALITY)
        quality_extra = {"state": reg["state"],
                         "in_domain": reg["in_domain"],
                         "class_mapping": reg["class_mapping"],
                         "app_domain": reg["app_domain"]}
    if not os.path.exists(npz_path):
        return _envelope("query_semantic_map", "ERROR", error="npz_missing",
                         source=npz_path)
    d = np.load(npz_path)
    sm = SemanticMap(points=d["points"], labels=d["labels"],
                     confidence=d["confidence"] if "confidence" in d else None,
                     instances=d["instances"] if "instances" in d else None,
                     source=source_kind)
    out = {"describe": sm.describe()}
    if cls is not None:
        out["class_count"] = int(np.sum(sm.labels == int(cls)))
    if region is not None:
        out["region_count"] = sm.region_query(region)["count"]
    if min_conf is not None:
        out["above_conf"] = int(sm.filter_confidence(min_conf).sum())
    env = _envelope("query_semantic_map", "OK", data=out, source=npz_path,
                    frame="map/camera_init",
                    quality=f"{source_kind}; UNKNOWN={sm.describe()['unknown_ratio']}")
    if quality_extra:
        env["quality_states"] = quality_extra
        env["dev_only"] = True   # not for formal device identification
    return env


def generate_report(sections):
    """Assemble a structured report envelope from tool outputs."""
    ok = sum(1 for s in sections if s.get("status") == "OK")
    return _envelope("generate_report", "OK",
                     data={"sections": len(sections), "ok_sections": ok,
                           "items": sections},
                     source="agent tools", frame="n/a",
                     quality="report built from tool envelopes; no fabricated metrics")


TOOLS = {
    "query_sensor_data": query_sensor_data,
    "query_map_region": query_map_region,
    "query_coverage": query_coverage,
    "query_semantic_map": query_semantic_map,
    "generate_report": generate_report,
}
