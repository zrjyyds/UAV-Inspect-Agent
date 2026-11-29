"""Deterministic Agent orchestration: task context, tool registry, call log, quality gate.

Quality states:
  VERIFIED_REFERENCE | UNVERIFIED_REFERENCE | MODEL_NOT_QUALIFIED | QUALIFIED_PREDICTION
"""
import json
import os

import numpy as np

from d2_03 import agent_tools as T

VERSION = "uav-agent-orchestrator/1.0"

# quality facts established by earlier UAV rounds
MODEL_QUALITY = {
    "inspection_ckpt": {
        "state": "DOMAIN_UNVERIFIED_PREDICTION",
        "val_mIoU": 0.8229,
        "holdout_mIoU": 0.8265,
        "holdout_OA": 0.9549,
        "holdout_scenes": 55,
        "note": "inspection model trained on legacy labelled scans; class names unverified",
    },
    "psnet5_geo_ckpt": {
        "state": "MODEL_NOT_QUALIFIED",
        "val_mIoU": 0.0489,
        "note": "PSNet5 domain, undertrained (600 steps), collapsed output",
    },
}
REFERENCE_QUALITY = {
    "auto_label_random10": {"state": "UNVERIFIED_REFERENCE",
                            "reason": "map->world transform not calibrated (0 common GT/SLAM samples)"},
}


class ToolRegistry:
    def __init__(self):
        self.tools = dict(T.TOOLS)
        self.calls = []

    def validate(self, name, kwargs):
        if name not in self.tools:
            return False, "unknown_tool"
        sig_ok = {
            "query_sensor_data": {"bag_path", "topic", "limit"},
            "query_map_region": {"points", "region", "class_labels", "label", "max_points"},
            "query_coverage": {"coverage_report"},
            "query_semantic_map": {"npz_path", "cls", "min_conf", "region", "source_kind", "model_id"},
            "generate_report": {"sections"},
        }[name]
        extra = set(kwargs) - sig_ok
        if extra:
            return False, "unexpected_args:%s" % ",".join(sorted(extra))
        return True, ""

    def call(self, name, **kwargs):
        ok, err = self.validate(name, kwargs)
        if not ok:
            entry = {"tool": name, "status": "REJECTED", "error": err}
            self.calls.append(entry)
            return entry
        try:
            res = self.tools[name](**kwargs)
        except Exception as e:  # defensive: tool must never kill the task
            res = {"tool": name, "status": "ERROR", "error": "%s: %s" % (type(e).__name__, e)}
        self.calls.append({"tool": name, "status": res.get("status"),
                           "source": res.get("source", ""), "quality": res.get("quality", "")})
        return res


def run_inspection_task(ctx):
    """Deterministic end-to-end inspection task with quality gating."""
    reg = ToolRegistry()
    log = {"version": VERSION, "task": ctx.get("task", "inspect_region"), "steps": []}

    # 1) historical lidar data
    r1 = reg.call("query_sensor_data", bag_path=ctx["tsfile_dir"], limit=2)
    log["steps"].append({"step": "query_sensor_data", "status": r1["status"],
                         "observed": (r1.get("data") or {}).get("n")})

    # 2) map region
    pts = np.asarray(ctx["map_points"])
    r2 = reg.call("query_map_region", points=pts, region=ctx["region"])
    log["steps"].append({"step": "query_map_region", "status": r2["status"],
                         "observed": (r2.get("data") or {}).get("count")})

    # 3) coverage
    r3 = reg.call("query_coverage", coverage_report=ctx["coverage"])
    log["steps"].append({"step": "query_coverage", "status": r3["status"],
                         "observed": (r3.get("data") or {}).get("coverage_ratio")})

    # 4) semantic quality gate
    model = MODEL_QUALITY.get(ctx.get("model_id", "inspection_ckpt"), {"state": "MODEL_NOT_QUALIFIED"})
    ref = REFERENCE_QUALITY.get(ctx.get("reference_id", ""), {"state": "UNVERIFIED_REFERENCE"})
    log["model_quality"] = model
    log["reference_quality"] = ref

    r4p = reg.call("query_semantic_map", npz_path=ctx["pred_npz"], cls=None,
                   source_kind="MODEL_PREDICTION", model_id=ctx.get("model_id"))
    log["steps"].append({"step": "query_semantic_map(prediction)", "status": r4p["status"],
                         "error": r4p.get("error")})
    r4r = reg.call("query_semantic_map", npz_path=ctx["ref_npz"], cls=None,
                   source_kind="REFERENCE_LABEL")
    log["steps"].append({"step": "query_semantic_map(reference)", "status": r4r["status"],
                         "quality": r4r.get("quality")})

    # 5) report with explicit evidence provenance
    observed = {"lidar_rows": (r1.get("data") or {}).get("n"),
                "map_points_in_region": (r2.get("data") or {}).get("count"),
                "coverage_ratio": (r3.get("data") or {}).get("coverage_ratio")}
    inferred = {"model": ctx.get("model_id"), "state": model["state"],
                "prediction_available": r4p["status"] == "OK"}
    reference = {"reference_id": ctx.get("reference_id"), "state": ref["state"],
                 "usable_for_metrics": ref["state"] == "VERIFIED_REFERENCE"}
    unconfirmed = []
    if ref["state"] != "VERIFIED_REFERENCE":
        unconfirmed.append("参考语义标签未通过坐标标定，不可用于精度计算")
    if model["state"] == "MODEL_NOT_QUALIFIED":
        unconfirmed.append("模型未通过质量门，预测不可作为设备定位依据")

    r5 = reg.call("generate_report", sections=[
        {"name": "observed", "status": "OK", "data": observed},
        {"name": "inferred", "status": "OK", "data": inferred},
        {"name": "reference", "status": ref["state"], "data": reference},
        {"name": "unconfirmed", "status": "OK", "data": unconfirmed},
    ])
    log["steps"].append({"step": "generate_report", "status": r5["status"]})
    log["report"] = {"observed": observed, "inferred": inferred,
                     "reference": reference, "unconfirmed": unconfirmed}
    log["call_log"] = reg.calls
    log["status"] = "OK" if all(s["status"] in ("OK",) or "REFUSED" in str(s["status"])
                                or "UNVERIFIED" in str(s["status"])
                                for s in log["steps"]) else "DEGRADED"
    return log


def main():
    root = "/opt/uav-inspect-agent"
    out = os.path.join(root, "outputs/agent_task")
    os.makedirs(out, exist_ok=True)
    d = np.load(os.path.join(root, "outputs/inspection_inference/labels.npz"))
    ctx = {
        "task": "inspect_region_and_report",
        "tsfile_dir": os.path.join(root, "outputs/d2_09_tsfile_full"),
        "map_points": d["points"][:4000],
        "region": (-13.1, 0.0, -8.1, 16.1, -1.0, 3.0),
        "coverage": {"cell": 1.0, "observed_cells": 417, "region_cells": 675, "coverage_ratio": 0.6178},
        "model_id": "inspection_ckpt",
        "reference_id": "auto_label_random10",
        "pred_npz": os.path.join(root, "outputs/inspection_inference/labels.npz"),
        "ref_npz": os.path.join(root, "outputs/auto_label_random10/auto_labels.npz"),
    }
    log = run_inspection_task(ctx)
    json.dump(log, open(os.path.join(out, "task_log.json"), "w"), indent=1, default=str)
    print(json.dumps({"status": log["status"], "steps": log["steps"],
                      "report": log["report"], "call_log": log["call_log"]},
                     indent=1, default=str)[:2000])


if __name__ == "__main__":
    main()
