"""Agent harness: model adapter + tool registry + budgeted runtime + trace.

Model adapters:
  * SimulatedModel   - deterministic policy for protocol/e2e testing (NOT an LLM)
  * OpenAICompatModel - real provider adapter, only usable when configured

The runtime never fixes a tool order itself: the model decides which tool to
call next; the runtime validates, executes, feeds results back, and stops on
final answer / budget exhaustion / cancellation.
"""
import json
import os
import time

ROOT = "/opt/uav-inspect-agent"
VERSION = "uav-agent-harness/1.0"

# --------------------------------------------------------------------------- tools
def _env_ok(data, source, quality="", frame="mixed"):
    return {"ok": True, "data": data, "source": source, "quality": quality,
            "frame": frame, "version": VERSION, "error": None}


def tool_list_experiments(a):
    """List experiments with their real runs and Bag asset ids."""
    from d2_03 import data_service as ds
    r = ds.list_experiments()
    items = []
    for e in r["data"]["items"]:
        runs = []
        for run in (e.get("runs") or []):
            runs.append({"run": run.get("run"), "asset_id": ("bag:" + run["bag"]) if run.get("bag") else None,
                         "size": run.get("bag_size"), "status": run.get("status")})
        items.append({"experiment_id": e["experiment_id"], "kind": e["kind"],
                      "path": e.get("path"), "run_count": len(runs), "runs": runs})
    return _env_ok({"count": len(items), "items": items,
                    "hint": "使用 runs[].asset_id 作为 get_bag_info / query_tsfile 的 asset_id"},
                   "outputs/", "experiment list with real run asset ids")


# ---------------------------------------------------------------- asset discovery
def tool_search_data_assets(a):
    """Search data assets by kind / name / experiment / scene / date; returns asset ids."""
    from d2_03 import data_query as q
    r = q.search_assets(kind=a.get("kind", "all"), name=a.get("name", ""),
                        experiment=a.get("experiment", ""), scene=a.get("scene", ""),
                        date_from=a.get("date_from", ""), date_to=a.get("date_to", ""),
                        page=int(a.get("page", 1)), page_size=int(a.get("page_size", 10)))
    d = r["data"]
    return _env_ok({"total": d["total"], "page": d["page"], "pages": d["pages"],
                    "items": [{"asset_id": i["asset_id"], "kind": i["kind"], "name": i["name"],
                               "size": i["size"], "experiment": i["experiment"],
                               "scene": i["scene"], "captured_at": i["captured_at"]}
                              for i in d["items"]],
                    "hint": "把 items[].asset_id 传给 get_bag_info / query_tsfile / verify_data_integrity"},
                   "d2_03.data_query.search_assets", "filter->count->paginate")


def tool_get_bag_info(a):
    from d2_03 import data_service as ds
    if not a.get("asset_id"):
        return {"ok": False, "error": "missing_args:asset_id", "version": VERSION,
                "hint": "先调用 list_experiments 取 runs[].asset_id，或调用 search_data_assets(kind='bag')"}
    r = ds.bag_info(a["asset_id"])
    if not r["ok"]:
        return {"ok": False, "error": r["error"], "source": a.get("asset_id", ""), "version": VERSION}
    d = r["data"]
    tps = [{"topic": k, "type": v["type"], "count": v["count"], "freq": v["freq"]}
           for k, v in d["topics"].items()]
    return _env_ok({"path": d["path"], "duration_s": round(d["duration"], 2),
                    "messages": d["messages"], "topics": len(d["topics"]),
                    "topic_list": tps, "size": d["size"],
                    "sha256": d["sha256"][:16] + "…", "readback": d["readback"]},
                   r["source"], "summary with topic names; raw bag stays remote")


def tool_query_tsfile(a):
    from d2_03 import data_service as ds
    r = ds.tsfile_info(a["asset_id"], a.get("offset", 0), a.get("limit", 3))
    if not r["ok"]:
        return {"ok": False, "error": r["error"], "source": a.get("asset_id", ""), "version": VERSION}
    d = r["data"]
    return _env_ok({"table": d["table"], "rows": d.get("row_count_returned"),
                    "query_method": d["query"]["method"],
                    "fallback": bool(d["query"].get("fallback")), "sha256": d["sha256"][:16] + "…"},
                   r["source"], "summary; native reader isolated in child process")


def tool_get_pointcloud_frame(a):
    from d2_03 import data_service as ds
    r = ds.tsfile_info(a["asset_id"], a.get("offset", 0), 1)
    if not r["ok"]:
        return {"ok": False, "error": r["error"], "source": a.get("asset_id", ""), "version": VERSION}
    rows = r["data"].get("rows") or [{}]
    row = rows[0]
    return _env_ok({"frame_meta": {k: row[k] for k in list(row)[:8]},
                    "query_method": r["data"]["query"]["method"]},
                   r["source"], "single frame metadata (no full point array into context)")


def tool_list_maps(_):
    from d2_03 import data_service as ds
    items = [a for a in ds.registry()["items"] if a["kind"] == "pcd"]
    return _env_ok({"count": len(items),
                    "items": [{"asset_id": a["asset_id"], "size": a["size"]} for a in items[:20]]},
                   "registry", "first 20 of actual PCD registry")


def tool_verify_data_integrity(a):
    from d2_03 import data_service as ds
    r = ds.verify_integrity(a["asset_id"])
    if not r["ok"]:
        return {"ok": False, "error": r["error"], "source": a.get("asset_id", ""), "version": VERSION}
    d = dict(r["data"])
    d["sha256"] = d.get("sha256", "")[:16] + "…"
    return _env_ok(d, r["source"], "sha256 + payload offsets verified")


def tool_get_data_provenance(_):
    from d2_03 import data_service as ds
    r = ds.provenance()
    if not r["ok"]:
        return {"ok": False, "error": r["error"], "source": "DATA_PROVENANCE.json", "version": VERSION}
    return _env_ok({"entries": len(r["data"]) if isinstance(r["data"], (list, dict)) else 1},
                   r["source"], "recorded provenance")


def tool_query_sensor_data(a):
    from d2_03 import agent_tools as T
    return T.query_sensor_data(a.get("bag_path"), a.get("topic"), a.get("limit", 2))


def tool_query_map_region(a):
    from d2_03 import agent_tools as T
    import numpy as np
    pts = np.asarray(a["points"])
    r = T.query_map_region(pts, a["region"], a.get("class_labels"), a.get("label"))
    r.pop("data", {}).get("sample")
    return r


def tool_query_coverage(a):
    from d2_03 import agent_tools as T
    if a.get("asset_id"):
        a = {"asset_id": a["asset_id"]}
    if a.get("coverage_report"):
        return T.query_coverage(a["coverage_report"])
    # compute real coverage from the actual cumulative map asset
    import numpy as np
    from d2_03 import data_service as ds
    from d2_03.coverage import GridCoverage
    aid = a.get("asset_id") or "pcd:outputs/offmap_v2_run1/cumulative_map.pcd"
    p, err = ds.resolve_asset(aid)
    if err:
        return {"ok": False, "error": err, "source": aid, "version": VERSION}
    from d2_03.map_manager import MapManager
    m = MapManager(p); m.load()
    pts = np.asarray(m.points if not callable(m.points) else m.points())[:, :3]
    xs, ys = pts[:, 0], pts[:, 1]
    cell = 1.0
    seen = set()
    for x, y in zip(xs, ys):
        seen.add((int(np.floor(x / cell)), int(np.floor(y / cell))))
    w = int(np.floor((xs.max() - xs.min()) / cell)) + 1
    h = int(np.floor((ys.max() - ys.min()) / cell)) + 1
    rep = {"cell_size_m": cell, "observed_cells": len(seen), "region_cells": w * h,
           "coverage_ratio": round(len(seen) / max(w * h, 1), 4),
           "points": int(len(pts)),
           "bbox": [round(float(xs.min()), 2), round(float(xs.max()), 2),
                    round(float(ys.min()), 2), round(float(ys.max()), 2)],
           "source_asset": aid}
    return T.query_coverage(rep)


def tool_list_semantic_maps(_):
    """List available semantic prediction/reference maps with their npz paths."""
    import os
    base = os.path.join(ROOT, "outputs")
    found = []
    for root, _dirs, files in os.walk(base):
        for fn in files:
            if fn in ("labels.npz", "auto_labels.npz"):
                p = os.path.join(root, fn)
                found.append({"npz_path": p, "kind": "prediction" if fn == "labels.npz" else "reference",
                              "dir": os.path.relpath(root, ROOT),
                              "size": os.path.getsize(p)})
    return _env_ok({"count": len(found), "items": found[:20],
                    "hint": "把 items[].npz_path 传给 query_semantic_map"},
                   "outputs/", "semantic npz assets on the robot side")


def tool_query_semantic_map(a):
    from d2_03 import agent_tools as T
    if not a.get("npz_path") and a.get("asset_id"):
        import os
        aid = a["asset_id"].split(":", 1)[-1]
        cand = os.path.join(ROOT, os.path.dirname(aid), "labels.npz")
        if os.path.exists(cand):
            a = dict(a, npz_path=cand)
    return T.query_semantic_map(a["npz_path"], a.get("cls"), a.get("min_conf"),
                                a.get("region"), a.get("source_kind", "MODEL_PREDICTION"),
                                a.get("model_id"))


def tool_generate_report(a):
    from d2_03 import agent_tools as T
    sections = a.get("sections") or []
    if not sections:
        return {"ok": False, "error": "empty_sections", "version": VERSION,
                "hint": "把已完成工具的结构化结果放入 sections=[{name,status,data}]；无证据不得生成成功报告"}
    return T.generate_report(sections)


# planning / action tools (offline simulation only)

def tool_query_env_state(a):
    """Current robot + map state: mode, map version, coverage, sim availability."""
    from d2_03 import live_patrol_tools as L
    return _env_ok(L.query_env_state(a), "d2_03.live_patrol_tools", "live state", "map/camera_init")


def tool_execute_local_patrol(a):
    """Fly a validated waypoint list in the live sim (deterministic safety gates)."""
    from d2_03 import live_patrol_tools as L
    r = L.execute_local_patrol(a)
    ok = bool(r.get("ok"))
    err = r.get("error")
    if not ok and not err:
        err = "flight_failed:%s" % (r.get("status") or "unknown")
        if r.get("stdout_tail"):
            err += " | " + r["stdout_tail"][-160:]
    return {"ok": ok, "data": r, "error": err,
            "reasons": r.get("reasons"), "hint": r.get("hint"),
            "source": "d2_03.live_patrol_tools", "version": VERSION,
            "quality": "REAL_GAZEBO_MOTION" if ok else "rejected_or_unavailable",
            "frame": "map/camera_init"}


def tool_snapshot_live_map(a):
    """Snapshot the live A-LOAM map as a new map version (real-time feedback)."""
    from d2_03 import live_patrol_tools as L
    r = L.snapshot_live_map(a)
    return {"ok": bool(r.get("ok")), "data": r if r.get("ok") else None,
            "error": None if r.get("ok") else r.get("error"), "hint": r.get("hint"),
            "source": "d2_03.live_patrol_tools", "version": VERSION,
            "quality": "live SLAM output (/laser_cloud_map)", "frame": "map/camera_init"}


def tool_rebuild_map(a):
    """Rebuild the cumulative map from the latest flight bag (new map version)."""
    from d2_03 import live_patrol_tools as L
    r = L.rebuild_map(a)
    return {"ok": bool(r.get("ok")), "data": r if r.get("ok") else None,
            "error": None if r.get("ok") else r.get("error"),
            "source": "d2_03.live_patrol_tools", "version": VERSION,
            "quality": "offline A-LOAM rebuild from the new bag", "frame": "map/camera_init"}


def tool_plan_local_patrol(a):
    """Propose a SMALL executable patrol inside the authorised envelope (<=0.45 m)."""
    import math
    import numpy as np
    from d2_03 import data_service as ds
    from d2_03.map_manager import MapManager
    radius = float(a.get("max_radius", 0.15))
    n_wp = int(min(int(a.get("max_waypoints", 4)), 6))
    z = float(a.get("altitude", 0.45))
    aid = a.get("asset_id") or "pcd:outputs/offmap_v2_run1/cumulative_map.pcd"
    p, err = ds.resolve_asset(aid)
    pts = None
    if not err:
        try:
            m = MapManager(p); m.load()
            pts = np.asarray(m.points if not callable(m.points) else m.points())[:, :3]
        except Exception:
            pts = None
    covered = []
    near = None
    if pts is not None and len(pts):
        near = pts[(np.abs(pts[:, 0]) <= radius + 0.2) & (np.abs(pts[:, 1]) <= radius + 0.2)]
    for ang in range(0, 360, 45):
        th = math.radians(ang)
        ux, uy = math.cos(th), math.sin(th)
        if near is not None and len(near):
            proj = near[:, 0] * ux + near[:, 1] * uy
            covered.append(int(np.sum(proj > 0.15)))
        else:
            covered.append(0)
    order = sorted(range(8), key=lambda i: covered[i])
    picked = sorted(order[:n_wp])          # keep angular order so segments stay short
    wps = []
    for idx in picked:
        ang = math.radians(idx * 45)
        pt = [round(radius * math.cos(ang), 3), round(radius * math.sin(ang), 3), z]
        prev = wps[-1] if wps else [0.0, 0.0, z]
        if math.dist(prev, pt) > 0.14:      # insert a midpoint to respect the segment gate
            mid = [round((prev[0] + pt[0]) / 2, 3), round((prev[1] + pt[1]) / 2, 3), z]
            wps.append(mid)
        wps.append(pt)
    wps = wps[:6]
    return _env_ok({"waypoints": wps, "count": len(wps), "max_radius": radius,
                    "altitude": z, "direction_angles_deg": [i * 45 for i in picked],
                    "coverage_by_direction": covered,
                    "hint": "把 waypoints 交给本地执行器（受远程安全校验）"},
                   "d2_03.agent_harness/plan_local_patrol",
                   "informed by actual map density per direction", "map/camera_init")


def tool_plan_scan(a):
    from d2_03 import planning_chain as P
    r = P.plan_scan(altitude=a.get("altitude", 1.2), max_waypoints=a.get("waypoints", 8))
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "version": VERSION}
    d = r["data"]
    return _env_ok({"waypoints": d["count"], "path_length_m": d["path_length_m"],
                    "extent": d["extent"], "mode": d["mode"],
                    "first_waypoint": d["waypoints"][0],
                    "note": "完整航点列请到路径规划工作台查看；此处仅返回摘要"},
                   r["source"], "coverage-driven boustrophedon over actual map extent", "map/camera_init")


def tool_plan_inspection(a):
    return _env_ok({"stations": a.get("stations", 0), "mode": "OFFLINE_SIMULATION"},
                   "d2_03.waypoint_executor", "offline planning only", "map/camera_init")


def tool_validate_path(a):
    from d2_03 import planning_chain as P
    wps = a.get("waypoints_list")
    if not wps:
        plan = P.plan_scan(max_waypoints=8)
        wps = plan["data"]["waypoints"] if plan.get("ok") else None
    r = P.validate_path(wps or [])
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "version": VERSION}
    return _env_ok(r["data"], r["source"], "envelope/segment/altitude checks", "map/camera_init")


def tool_execute_waypoints(a):
    from d2_03 import planning_chain as P
    wps = a.get("waypoints_list")
    if not wps:
        plan = P.plan_scan(max_waypoints=8)
        wps = plan["data"]["waypoints"] if plan.get("ok") else None
    r = P.execute_waypoints(wps or [], speed=a.get("speed", 1.5))
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "version": VERSION}
    d = r["data"]
    return _env_ok({"executed": d["executed"], "simulated": d["simulated"],
                    "duration_s": d["duration_s"], "samples": d["samples"],
                    "all_arrived": d["all_arrived"], "mode": d["mode"]},
                   r["source"], "offline trajectory only; no MAVROS/Gazebo/vehicle", "map/camera_init")


def tool_query_task_status(a):
    return _env_ok({"task_id": a.get("task_id"), "state": "SIMULATED"}, "action/offline",
                   "offline simulation")


def tool_cancel_task(a):
    return _env_ok({"task_id": a.get("task_id"), "cancelled": True}, "action/offline",
                   "offline simulation")


TOOLS = {
    # data management (new)
    "list_experiments": (tool_list_experiments, {"type": "object", "properties": {}}, []),
    "get_bag_info": (tool_get_bag_info, {"type": "object", "properties": {"asset_id": {"type": "string"}}, "required": ["asset_id"]}, ["asset_id"]),
    "query_tsfile": (tool_query_tsfile, {"type": "object", "properties": {"asset_id": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}}, "required": ["asset_id"]}, ["asset_id"]),
    "get_pointcloud_frame": (tool_get_pointcloud_frame, {"type": "object", "properties": {"asset_id": {"type": "string"}, "offset": {"type": "integer"}}, "required": ["asset_id"]}, ["asset_id"]),
    "search_data_assets": (tool_search_data_assets, {"type": "object", "properties": {
        "kind": {"type": "string"}, "name": {"type": "string"},
        "experiment": {"type": "string"}, "scene": {"type": "string"},
        "date_from": {"type": "string"}, "date_to": {"type": "string"},
        "page": {"type": "integer"}, "page_size": {"type": "integer"}}, "required": []}, []),
    "list_semantic_maps": (tool_list_semantic_maps, {"type": "object", "properties": {}}, []),
    "list_maps": (tool_list_maps, {"type": "object", "properties": {}}, []),
    "verify_data_integrity": (tool_verify_data_integrity, {"type": "object", "properties": {"asset_id": {"type": "string"}}, "required": ["asset_id"]}, ["asset_id"]),
    "get_data_provenance": (tool_get_data_provenance, {"type": "object", "properties": {}}, []),
    # environment (existing)
    "query_sensor_data": (tool_query_sensor_data, {"type": "object", "properties": {"bag_path": {"type": "string"}, "limit": {"type": "integer"}}}, []),
    "query_map_region": (tool_query_map_region, {"type": "object", "properties": {"points": {"type": "array"}, "region": {"type": "array"}}, "required": ["points", "region"]}, ["points", "region"]),
    "query_coverage": (tool_query_coverage, {"type": "object", "properties": {"asset_id": {"type": "string"}, "coverage_report": {"type": "object"}}}, []),
    "query_semantic_map": (tool_query_semantic_map, {"type": "object", "properties": {"npz_path": {"type": "string"}, "asset_id": {"type": "string"}, "model_id": {"type": "string"}, "source_kind": {"type": "string"}}, "required": []}, []),
    "generate_report": (tool_generate_report, {"type": "object", "properties": {"sections": {"type": "array"}}}, []),
    # planning / action (offline)
    "query_env_state": (tool_query_env_state, {"type": "object", "properties": {}}, []),
    "execute_local_patrol": (tool_execute_local_patrol, {"type": "object", "properties": {
        "waypoints": {"type": "array"}}, "required": ["waypoints"]}, ["waypoints"]),
    "snapshot_live_map": (tool_snapshot_live_map, {"type": "object", "properties": {}}, []),
    "rebuild_map": (tool_rebuild_map, {"type": "object", "properties": {}}, []),
    "plan_local_patrol": (tool_plan_local_patrol, {"type": "object", "properties": {
        "max_radius": {"type": "number"}, "max_waypoints": {"type": "integer"},
        "altitude": {"type": "number"}, "asset_id": {"type": "string"}}, "required": []}, []),
    "plan_scan": (tool_plan_scan, {"type": "object", "properties": {"waypoints": {"type": "integer"}}}, []),
    "plan_inspection": (tool_plan_inspection, {"type": "object", "properties": {"stations": {"type": "integer"}}}, []),
    "validate_path": (tool_validate_path, {"type": "object", "properties": {"waypoints": {"type": "integer"}}}, []),
    "execute_waypoints": (tool_execute_waypoints, {"type": "object", "properties": {}}, []),
    "query_task_status": (tool_query_task_status, {"type": "object", "properties": {"task_id": {"type": "string"}}}, []),
    "cancel_task": (tool_cancel_task, {"type": "object", "properties": {"task_id": {"type": "string"}}}, []),
}


def schemas():
    return [{"type": "function", "function": {"name": n, "description": n,
                                              "parameters": s[1]}} for n, s in TOOLS.items()]


# --------------------------------------------------------------------------- adapters
class SimulatedModel:
    """Deterministic policy used for protocol tests. NOT a language model."""

    name = "simulated-policy"
    is_real_llm = False

    def __init__(self):
        self.tokens = 0

    def generate(self, messages, tools):
        task = ""
        for m in messages:
            if m["role"] == "user":
                task = m["content"]
        done = [t["tool"] for t in messages if t.get("role") == "tool"]
        self.tokens += 40 + len(task) // 4
        plan = []
        low = task.lower()
        if any(k in task for k in ("bag", "实验", "采集")):
            plan += ["list_experiments", "get_bag_info"]
        if any(k in task for k in ("完整性", "校验", "integrity")):
            plan += ["verify_data_integrity"]
        if any(k in task for k in ("tsfile", "雷达", "时间范围")):
            plan += ["query_tsfile"]
        if any(k in task for k in ("地图", "覆盖", "coverage")):
            plan += ["list_maps", "query_coverage"]
        if any(k in task for k in ("语义", "semantic", "类别")):
            plan += ["query_semantic_map"]
        if any(k in task for k in ("规划", "扫描", "plan")):
            plan += ["plan_scan", "validate_path", "execute_waypoints"]
        if any(k in task for k in ("来源", "provenance")):
            plan += ["get_data_provenance"]
        if "report" in low or "报告" in task or not plan:
            plan += ["generate_report"]
        for t in plan:
            if t not in done:
                return {"type": "tool_call", "tool": t, "args": {},
                        "call_id": "sim_call_" + str(len(done))}
        return {"type": "final", "content": "巡检任务完成（模拟模型，仅协议验证）"}


class OpenAICompatModel:
    """OpenAI-compatible adapter. Requires explicit configuration; never logs the key."""

    name = "openai-compatible"
    is_real_llm = True

    def __init__(self, base_url, model, api_key, timeout=60):
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout
        self._key = api_key
        self.tokens = 0

    @staticmethod
    def from_env():
        base = os.environ.get("UAV_AGENT_BASE_URL")
        model = os.environ.get("UAV_AGENT_MODEL")
        key = os.environ.get("UAV_AGENT_API_KEY")
        if not (base and model and key):
            return None
        return OpenAICompatModel(base, model, key)

    def generate(self, messages, tools):
        import urllib.request
        payload = {"model": self.model, "messages": messages,
                   "tools": tools, "tool_choice": "auto"}
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self._key})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            body = json.loads(r.read().decode())
        self.tokens += int((body.get("usage") or {}).get("total_tokens", 0))
        msg = body["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        if calls:
            c = calls[0]
            return {"type": "tool_call", "tool": c["function"]["name"],
                    "args": json.loads(c["function"].get("arguments") or "{}"),
                    "call_id": c.get("id")}
        return {"type": "final", "content": msg.get("content", "")}


# --------------------------------------------------------------------------- runtime
class AgentRuntime:
    def __init__(self, model, tools=None, max_steps=8, time_budget=120, token_budget=20000):
        self.model = model
        self.tools = tools or TOOLS
        self.max_steps = max_steps
        self.time_budget = time_budget
        self.token_budget = token_budget
        self.cancelled = False
        self.trace = []

    def cancel(self):
        self.cancelled = True

    def run(self, task, context=None):
        ctx = context or {}
        messages = [{"role": "system", "content":
                     "你是无人机巡检数据助理。只能通过工具获取证据；"
                     "语义结果未通过类别映射与应用域评价，不得当作正式设备识别结论；"
                     "行动工具仅离线模拟。"},
                    {"role": "user", "content": task}]
        t0 = time.time()
        steps = []
        final = None
        for i in range(self.max_steps):
            if self.cancelled:
                final = {"type": "cancelled"}
                break
            if time.time() - t0 > self.time_budget:
                final = {"type": "time_budget_exceeded"}
                break
            if getattr(self.model, "tokens", 0) > self.token_budget:
                final = {"type": "token_budget_exceeded"}
                break
            dec = self.model.generate(messages, schemas())
            if dec.get("type") == "final":
                final = dec
                break
            name, args = dec.get("tool", ""), self._apply_context(dec.get("args") or {}, ctx)
            call_id = dec.get("call_id") or ("call_" + str(len(steps)))
            messages.append({"role": "assistant", "content": None,
                             "tool_calls": [{"id": call_id, "type": "function",
                                             "function": {"name": name,
                                                          "arguments": json.dumps(args)}}]})
            spec = self.tools.get(name)
            if not spec:
                steps.append({"step": i + 1, "tool": name, "status": "REJECTED",
                              "error": "unknown_tool"})
                messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                                 "content": json.dumps({"ok": False, "error": "unknown_tool"})})
                continue
            missing = [k for k in spec[2] if k not in args]
            if missing:
                steps.append({"step": i + 1, "tool": name, "status": "REJECTED",
                              "error": "missing_args:" + ",".join(missing)})
                messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                                 "content": json.dumps({"ok": False, "error": "missing_args"})})
                continue
            try:
                res = spec[0](args)
            except Exception as e:
                res = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
            ok_norm = bool(res.get("ok")) or res.get("status") == "OK"
            status = "OK" if ok_norm else ("GATED" if res.get("status") == "REFUSED" else "ERROR")
            steps.append({"step": i + 1, "tool": name, "call_id": call_id,
                          "args": self._redact(args), "status": status,
                          "source": res.get("source"), "quality": res.get("quality"),
                          "data": self._trim(res.get("data")), "error": res.get("error")})
            messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                             "content": json.dumps(res)[:2000]})
        if final is None:
            final = {"type": "step_budget_exceeded"}
        rep = {"version": VERSION, "task": task, "model": getattr(self.model, "name", "?"),
               "is_real_llm": getattr(self.model, "is_real_llm", False),
               "steps": steps, "final": final,
               "elapsed_s": round(time.time() - t0, 2),
               "tokens": getattr(self.model, "tokens", 0),
               "budget": {"max_steps": self.max_steps, "time": self.time_budget,
                          "tokens": self.token_budget},
               "cancelled": self.cancelled}
        self.trace.append(rep)
        return rep

    @staticmethod
    def _apply_context(args, ctx):
        a = dict(args)
        if "asset_id" not in a and "asset_id" in ctx.get("defaults", {}):
            a["asset_id"] = ctx["defaults"]["asset_id"]
        for k in ("npz_path", "bag_path", "points", "region"):
            if k not in a and k in ctx.get("defaults", {}):
                a[k] = ctx["defaults"][k]
        if "npz_path" in a and a["npz_path"] in ctx.get("aliases", {}):
            a["npz_path"] = ctx["aliases"][a["npz_path"]]
        return a

    @staticmethod
    def _redact(args):
        return {k: v for k, v in args.items() if "key" not in k.lower() and "token" not in k.lower()}

    @staticmethod
    def _trim(data, limit=600):
        if data is None:
            return None
        s = json.dumps(data, default=str)
        return data if len(s) <= limit else {"truncated": True, "preview": s[:limit]}


def model_status():
    real = OpenAICompatModel.from_env()
    return {"real_llm_configured": bool(real),
            "simulated_available": True,
            "required_env": ["UAV_AGENT_BASE_URL", "UAV_AGENT_MODEL", "UAV_AGENT_API_KEY"],
            "note": "未配置真实模型时只运行模拟模型，不能判定真实 LLM Agent 通过"}
