#!/usr/bin/env python3
"""Local-only WebSocket/WebGL backend for the two-world industrial capture."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import signal
import subprocess
import time
from datetime import datetime, timezone

from aiohttp import WSMsgType, web

ROOT = "/opt/uav-inspect-agent"
SCENES = os.path.join(ROOT, "p3_gazebo_gt", "industrial_catalog.json")
CAP04_RUN = os.path.join(ROOT, "outputs", "cap04_capture_20261123T132321Z")
PORT = int(os.environ.get("P3_WEB_PORT", "8765"))
HOST = "127.0.0.1"
STATE = {"status": "READY", "run_id": None, "out": None, "error": None,
         "last_frame": None, "last_frame_at": None, "scene": None, "readback": None,
         "bag": None, "tsfile": None, "proc": None, "monitor": None}
CLIENTS: set[web.WebSocketResponse] = set()


async def broadcast(payload):
    dead = []
    text = json.dumps(payload)
    for ws in list(CLIENTS):
        try:
            await ws.send_str(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        CLIENTS.discard(ws)


def sync_final():
    out = STATE.get("out")
    if not out:
        return
    sp = os.path.join(out, "summary.json")
    if not os.path.exists(sp):
        return
    try:
        s = json.load(open(sp))
    except Exception:
        return
    if s.get("status") in ("COMPLETE", "PARTIAL"):
        STATE["status"] = s["status"]
        for row in s.get("scenes", []):
            if row.get("readback"):
                STATE["readback"] = row["readback"]
            if row.get("bag"):
                STATE["bag"] = row["bag"]
            if row.get("tsfile"):
                STATE["tsfile"] = row["tsfile"]
            elif row.get("scene_id"):
                STATE["tsfile"] = os.path.join(out, row["scene_id"], "tsfile")


def status_payload(extra=None):
    sync_final()
    age = None
    if STATE["last_frame_at"]:
        age = max(0.0, time.time() - STATE["last_frame_at"])
    p = {"type": "status", "status": STATE["status"], "run_id": STATE["run_id"],
         "out": STATE["out"], "scene": STATE["scene"], "last_frame_age_s": age,
         "readback": STATE["readback"], "bag": STATE["bag"], "tsfile": STATE["tsfile"],
         "error": STATE["error"], "last_frame": STATE["last_frame"]}
    if extra:
        p.update(extra)
    return p


async def index(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "index.html"))


async def capture04(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "capture12.html"))


async def capture09(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "capture12.html"))


async def capture12(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "capture12.html"))


async def world_common(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "world_common.js"))


async def world_renderer3d(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "world_renderer3d.js"))


async def planning12(request):
    return web.FileResponse(os.path.join(ROOT, "p3_web", "planning12.html"))


async def api_status(request):
    return web.json_response(status_payload())


def _catalog():
    with open(SCENES) as f:
        return json.load(f)


async def api_scenes(request):
    c = _catalog()
    return web.json_response({"catalog_version": c.get("catalog_version"),
                              "max_scenes": c.get("max_scenes", 2),
                              "scenes": c.get("scenes", [])})


async def api_history(request):
    base = os.path.join(ROOT, "outputs", "industrial_capture")
    runs = []
    if os.path.isdir(base):
        for name in sorted(os.listdir(base), reverse=True):
            d = os.path.join(base, name)
            sp = os.path.join(d, "summary.json")
            if not os.path.isfile(sp):
                continue
            try:
                s = json.load(open(sp))
            except Exception:
                continue
            runs.append({"run_id": name, "status": s.get("status"),
                         "scenes": [x.get("scene_id") for x in s.get("scenes", [])]})
    return web.json_response({"runs": runs[:20]})


async def api_frame(request):
    run_id = request.query.get("run_id", "")
    scene_id = request.query.get("scene_id", "")
    try:
        idx = int(request.query.get("frame", "-1"))
    except Exception:
        return web.json_response({"error": "bad frame"}, status=400)
    if not re.fullmatch(r"\d{8}T\d{6}Z", run_id):
        return web.json_response({"error": "bad run_id"}, status=400)
    if scene_id not in {"sceneA", "sceneB"} or not (0 <= idx <= 4):
        return web.json_response({"error": "bad scene/frame"}, status=400)
    root = os.path.join(ROOT, "outputs", "industrial_capture", run_id)
    summary_path = os.path.join(root, "summary.json")
    if not os.path.isfile(summary_path):
        return web.json_response({"error": "run not complete"}, status=404)
    summary = json.load(open(summary_path))
    if scene_id not in [x.get("scene_id") for x in summary.get("scenes", [])]:
        return web.json_response({"error": "scene not in run"}, status=400)
    fp = os.path.join(root, scene_id, f"live_{idx:02d}.json")
    if not os.path.isfile(fp):
        return web.json_response({"error": "frame unavailable"}, status=404)
    with open(fp) as f:
        fr = json.load(f)
    cat = _catalog()
    scene = next((s for s in cat.get("scenes", []) if s["scene_id"] == scene_id), {})
    row = next((x for x in summary.get("scenes", []) if x.get("scene_id") == scene_id), {})
    fr.update({"type": "frame", "mode": "REPLAY", "run_id": run_id,
               "frame_uid": f"{run_id}/{scene_id}/{idx:02d}",
               "out": root, "bag": row.get("bag"), "tsfile": row.get("tsfile"),
               "readback": row.get("readback"),
               "sensor_pose": scene.get("sensor_pose"),
               "pose_provenance": f"{SCENES}#{scene_id}",
               "source_hash": hashlib.sha256(open(fp, "rb").read()).hexdigest()})
    return web.json_response(fr)


async def api_cap04_summary(request):
    p = os.path.join(CAP04_RUN, "accumulated", "accumulated_manifest.json")
    if not os.path.isfile(p):
        return web.json_response({"error": "capture04 accumulation missing"}, status=404)
    return web.json_response(json.load(open(p)))


async def api_cap04_cloud(request):
    import numpy as np
    p = os.path.join(CAP04_RUN, "accumulated", "accumulated_world_cloud.npz")
    if not os.path.isfile(p):
        return web.json_response({"error": "cloud missing"}, status=404)
    z = np.load(p, allow_pickle=True)
    pts = z["points"]; sem = z["semantic_id"]; st = z["station"]
    step = max(1, len(pts) // 30000)
    idx = np.arange(0, len(pts), step)
    return web.json_response({"points": pts[idx].round(3).tolist(),
                              "semantic_id": sem[idx].tolist(),
                              "station": st[idx].tolist(),
                              "total_points": int(len(pts)),
                              "display_points": int(len(idx)),
                              "source": "cap04_capture_20261123T132321Z"})


async def api_cap12_world(request):
    import gzip
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture12", "world_visual_25_display.json")
    gz = p + ".gz"
    if os.path.isfile(gz):
        with open(gz, "rb") as f:
            body = f.read()
        return web.Response(body=body, content_type="application/json",
                            headers={"Content-Encoding": "gzip",
                                     "Cache-Control": "public, max-age=86400"})
    if not os.path.isfile(p):
        return web.json_response({"error": "world visual missing"}, status=404)
    resp = web.FileResponse(p)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


async def api_cap05_mesh(request):
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture05", "world_mesh.json")
    if not os.path.isfile(p):
        return web.json_response({"error": "mesh export missing"}, status=404)
    return web.FileResponse(p)


async def api_cap04_world(request):
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture04", "world_catalog.json")
    if not os.path.isfile(p):
        return web.json_response({"error": "world catalog missing"}, status=404)
    return web.json_response(json.load(open(p)))


async def api_cap04_frame(request):
    import numpy as np
    scene = request.query.get("scene", "")
    try:
        idx = int(request.query.get("frame", "0"))
    except Exception:
        return web.json_response({"error": "bad frame"}, status=400)
    if scene not in {"random10_s0", "random10_s1", "random10_s2"} or idx not in (0, 1):
        return web.json_response({"error": "bad station/frame"}, status=400)
    p = os.path.join(CAP04_RUN, scene, "p3_dataset", "samples", f"{scene}_f{idx:02d}", "points.npz")
    if not os.path.isfile(p):
        return web.json_response({"error": "frame missing"}, status=404)
    z = np.load(p)
    return web.json_response({"scene_id": scene, "frame_index": idx,
                              "points": z["points"].round(3).tolist(),
                              "semantic_id": z["semantic_id"].tolist(),
                              "instance_id": z["instance_id"].tolist(),
                              "mode": "REPLAY", "source": p})


async def api_cap04_plan(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON required"}, status=400)
    points = body.get("stations")
    if not isinstance(points, list) or not (1 <= len(points) <= 8):
        return web.json_response({"error": "1..8 stations required"}, status=400)
    for p in points:
        try:
            x, y, z = float(p["x"]), float(p["y"]), float(p["z"])
        except Exception:
            return web.json_response({"error": "station x/y/z required"}, status=400)
        if not (-13.1 <= x <= 13.1 and -8.1 <= y <= 16.1 and 0.3 <= z <= 2.4):
            return web.json_response({"error": "station outside room bounds"}, status=400)
    p = os.path.join(CAP04_RUN, "plan_draft.json")
    with open(p, "w") as f:
        json.dump({"version": "draft-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
                   "status": "DRAFT", "stations": points,
                   "note": "geometry-only draft; no capture/arming"}, f, indent=2)
    return web.json_response({"ok": True, "status": "DRAFT", "plan": p,
                              "note": "not auto-executed"})


CAP09_RUNS = [
    {"run_id": "cap08_static_capture_20261124T031655Z", "room_id": "random10", "room_type": "base1", "status": "COMPLETE",
     "scenes": ["cap08_s0", "cap08_s1"],
     "root": os.path.join(ROOT, "outputs", "cap08_static_capture_20261124T031655Z"),
     "cloud": os.path.join(ROOT, "outputs", "cap08_static_capture_20261124T031655Z", "accumulated", "accumulated_world_cloud.npz"),
     "source": "CAP08 real 2-station static"},
    {"run_id": "cap04_capture_20261123T132321Z", "room_id": "random10", "room_type": "base1", "status": "COMPLETE",
     "scenes": ["random10_s0", "random10_s1", "random10_s2"],
     "root": os.path.join(ROOT, "outputs", "cap04_capture_20261123T132321Z"),
     "cloud": os.path.join(ROOT, "outputs", "cap04_capture_20261123T132321Z", "accumulated", "accumulated_world_cloud.npz"),
     "source": "CAP04 real 3-station static"},
    {"run_id": "cap05_confirmed_capture_20261123T153608Z", "room_id": "random10", "room_type": "base1", "status": "COMPLETE",
     "scenes": ["cap05c_s0", "cap05c_s1"],
     "root": os.path.join(ROOT, "outputs", "cap05_confirmed_capture_20261123T153608Z"),
     "cloud": os.path.join(ROOT, "p3_gazebo_gt", "capture09", "cap05_accum", "accumulated_world_cloud.npz"),
     "source": "CAP05 confirmed 2-station static"},
]


async def api_cap11_rooms(request):
    return web.json_response({"rooms": [
        {"room_id": "random10", "room_type": "base1", "display": "随机工业房间 10（base1）", "imported": True, "runs": 3},
        {"room_id": "random0", "room_type": "base1", "display": "随机工业房间 0（base1，试点）", "imported": True, "runs": 0},
        {"room_id": "random2", "room_type": "base3", "display": "随机工业房间 2（base3，未导入）", "imported": False, "runs": 0}]})


async def api_cap09_runs(request):
    return web.json_response({"runs": [{k: v for k, v in r.items() if k not in ("root", "cloud")}
                                      for r in CAP09_RUNS]})


async def api_cap09_cloud(request):
    import numpy as np
    run = request.query.get("run", CAP09_RUNS[0]["run_id"])
    row = next((r for r in CAP09_RUNS if r["run_id"] == run), None)
    if row is None or not os.path.isfile(row["cloud"]):
        return web.json_response({"error": "cloud missing"}, status=404)
    z = np.load(row["cloud"], allow_pickle=True)
    pts = z["points"]; sem = z["semantic_id"]; st = z["station"]
    step = max(1, len(pts) // 30000)
    idx = np.arange(0, len(pts), step)
    return web.json_response({"run_id": run, "points": pts[idx].round(3).tolist(),
                              "semantic_id": sem[idx].tolist(), "station": st[idx].tolist(),
                              "total_points": int(len(pts)), "display_points": int(len(idx)),
                              "scenes": row["scenes"], "status": row["status"]})


async def api_cap09_frame(request):
    import numpy as np
    run = request.query.get("run", CAP09_RUNS[0]["run_id"])
    scene = request.query.get("scene", "")
    try:
        idx = int(request.query.get("frame", "0"))
    except Exception:
        return web.json_response({"error": "bad frame"}, status=400)
    row = next((r for r in CAP09_RUNS if r["run_id"] == run), None)
    if row is None or scene not in row["scenes"] or not (0 <= idx <= 9):
        return web.json_response({"error": "bad run/scene/frame"}, status=400)
    p = os.path.join(row["root"], scene, "p3_dataset", "samples", f"{scene}_f{idx:02d}", "points.npz")
    if not os.path.isfile(p):
        return web.json_response({"error": "frame missing"}, status=404)
    z = np.load(p)
    return web.json_response({"run_id": run, "scene_id": scene, "frame_index": idx,
                              "points": z["points"].round(3).tolist(),
                              "semantic_id": z["semantic_id"].tolist(),
                              "instance_id": z["instance_id"].tolist(), "mode": "REPLAY"})


async def _draft_json(payload):
    return web.json_response(payload)


async def api_cap12_drafts_list(request):
    import p3_web.draft_store as ds
    room = request.query.get("room")
    if not room:
        return web.json_response({"error": "room required"}, status=400)
    try:
        return web.json_response({"drafts": ds.list_room(room)})
    except ds.DraftError as e:
        return web.json_response({"error": str(e)}, status=e.status)


async def api_cap12_drafts_create(request):
    import p3_web.draft_store as ds
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON required"}, status=400)
    if body.get("status") not in (None, "DRAFT"):
        return web.json_response({"error": "only DRAFT allowed"}, status=400)
    try:
        return web.json_response(ds.create(body.get("room_id"), body.get("name"), body.get("stations", []),
                                           body.get("params"), body.get("route_kind"),
                                           body.get("frame_id"), body.get("template_source")), status=201)
    except ds.DraftError as e:
        return web.json_response({"error": str(e)}, status=e.status)


async def api_cap12_drafts_get(request):
    import p3_web.draft_store as ds
    ver = request.query.get("version")
    try:
        return web.json_response(ds.get(request.match_info["id"], ver))
    except ds.DraftError as e:
        return web.json_response({"error": str(e)}, status=e.status)


async def api_cap12_drafts_update(request):
    import p3_web.draft_store as ds
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON required"}, status=400)
    if body.get("status") not in (None, "DRAFT"):
        return web.json_response({"error": "only DRAFT allowed"}, status=400)
    try:
        return web.json_response(ds.update(request.match_info["id"], body.get("expected_version"),
                                           body.get("name"), body.get("stations", []),
                                           body.get("params"), body.get("route_kind"),
                                           body.get("frame_id"), body.get("template_source")))
    except ds.DraftError as e:
        return web.json_response({"error": str(e)}, status=e.status)


async def api_cap12_drafts_delete(request):
    import p3_web.draft_store as ds
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON required"}, status=400)
    try:
        return web.json_response(ds.delete(request.match_info["id"], body.get("expected_version")))
    except ds.DraftError as e:
        return web.json_response({"error": str(e)}, status=e.status)


async def api_cap12_drafts_restore(request):
    import p3_web.draft_store as ds
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON required"}, status=400)
    try:
        return web.json_response(ds.restore(request.match_info["id"], body.get("version")))
    except ds.DraftError as e:
        return web.json_response({"error": str(e)}, status=e.status)


async def api_cap12_templates(request):
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture07", "history_templates.json")
    if not os.path.isfile(p):
        return web.json_response({"error": "templates missing"}, status=404)
    return web.json_response(json.load(open(p)))


async def api_cap12_auto(request):
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture07", "gen", "plan.json")
    if not os.path.isfile(p):
        return web.json_response({"error": "auto plan missing"}, status=404)
    plan = json.load(open(p))
    return web.json_response({"status": "DRAFT", "source": "CAP07 auto planner",
                              "plan_id": plan.get("plan_id"), "stations": [x["pose"] for x in plan.get("selected", [])],
                              "selected_count": plan.get("selected_count"),
                              "note": "GEOMETRY_PARTIAL; no execution"})

async def api_cap12_versions(request):
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture05", "replan_versions.json")
    if not os.path.isfile(p):
        return web.json_response({"versions": [], "current_version": 0})
    return web.json_response(json.load(open(p)))


async def api_cap09_timeline(request):
    run = request.query.get("run", CAP09_RUNS[0]["run_id"])
    row = next((r for r in CAP09_RUNS if r["run_id"] == run), None)
    if row is None:
        return web.json_response({"error": "unknown run"}, status=400)
    frames = []
    for scene in row["scenes"]:
        d = os.path.join(row["root"], scene, "p3_dataset", "samples")
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d), key=lambda x: x):
            if not name.startswith(scene + "_f"):
                continue
            try:
                idx = int(name.rsplit("_f", 1)[1])
            except Exception:
                continue
            p = os.path.join(d, name, "points.npz")
            if not os.path.isfile(p):
                continue
            frames.append({"scene_id": scene, "frame_index": idx, "frame_uid": f"{run}/{scene}/{idx:02d}",
                           "source": "manifest/sample path order; discrete playback"})
    return web.json_response({"run_id": run, "frames": frames, "count": len(frames),
                              "timing": "DISCRETE_1_FPS; no claimed LiDAR Hz"})


async def api_cap05_plan(request):
    p = os.path.join(ROOT, "p3_gazebo_gt", "capture05", "plan_draft.json")
    if not os.path.isfile(p):
        p = os.path.join(ROOT, "p3_gazebo_gt", "capture05", "plan.json")
    if not os.path.isfile(p):
        return web.json_response({"error": "plan missing"}, status=404)
    return web.json_response(json.load(open(p)))


async def api_cap05_replan(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON required"}, status=400)
    if body.get("scene_id") != "random10":
        return web.json_response({"error": "scene_id must be random10"}, status=400)
    try:
        from p3_gazebo_gt.cap05_replan import replan
        result, code = replan(body.get("stations"), body.get("expected_version"),
                              body.get("action", "edit"), bool(body.get("confirm")))
    except Exception as e:
        return web.json_response({"error": str(e)}, status=400)
    return web.json_response(result, status=code)


async def api_start(request):
    if STATE["proc"] and STATE["proc"].poll() is None:
        return web.json_response({"error": "job already running"}, status=409)
    if not os.path.exists(SCENES):
        return web.json_response({"error": "scenes manifest missing"}, status=500)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "JSON body required"}, status=400)
    requested = body.get("scene_ids")
    if not isinstance(requested, list) or not (1 <= len(requested) <= 2):
        return web.json_response({"error": "select 1 or 2 scene_ids"}, status=400)
    if len(requested) != len(set(requested)):
        return web.json_response({"error": "duplicate scene_id"}, status=400)
    catalog = _catalog()
    by_id = {s["scene_id"]: s for s in catalog.get("scenes", []) if s.get("selectable")}
    for sid in requested:
        if sid not in by_id:
            return web.json_response({"error": f"scene not allowlisted: {sid}"}, status=400)
        if not os.path.isfile(by_id[sid]["world"]):
            return web.json_response({"error": f"world missing: {sid}"}, status=409)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = os.path.join(ROOT, "outputs", "industrial_capture", run_id)
    os.makedirs(out, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "ROS_VERSION": "1",
        "ROS_PACKAGE_PATH": "/opt/ros/noetic/share",
        "ROS_MASTER_URI": os.environ.get("ROS_MASTER_URI", "http://127.0.0.1:11311"),
        "PYTHONPATH": ROOT + ":/opt/ros/noetic/lib/python3/dist-packages",
        "LD_LIBRARY_PATH": ROOT + "/p3_gazebo_gt/build/devel/lib:/opt/ros/noetic/lib:"
                           "/opt/conda/envs/tsfile_py310/lib/python3.10/site-packages/tsfile",
        "GAZEBO_PLUGIN_PATH": ROOT + "/p3_gazebo_gt/build/devel/lib",
        "GAZEBO_MODEL_PATH": ROOT + "/assets/user_worlds/pilot_two/models:"
                             + ROOT + "/p3_gazebo_gt/models:/usr/share/gazebo-11/models",
    })
    proc = subprocess.Popen(
        ["/opt/conda/envs/tsfile_py310/bin/python", os.path.join(ROOT, "p3_gazebo_gt", "industrial_runner.py"),
         "--scenes", SCENES, "--out", out, "--run-id", run_id,
         "--scene-ids", ",".join(requested)],
        cwd=ROOT, env=env, stdout=open(os.path.join(out, "runner.log"), "wb"),
        stderr=subprocess.STDOUT, start_new_session=True)
    STATE.update({"status": "LOADING_WORLD", "run_id": run_id, "out": out, "error": None,
                  "last_frame": None, "last_frame_at": None, "scene": None,
                  "readback": None, "bag": None, "tsfile": None, "proc": proc})
    STATE["monitor"] = None
    return web.json_response({"ok": True, "run_id": run_id, "out": out})


async def monitor(out):
    events = os.path.join(out, "run_events.jsonl")
    offset = 0
    while True:
        if os.path.exists(events):
            with open(events, "r") as f:
                f.seek(offset)
                for line in f:
                    offset = f.tell()
                    try:
                        ev = json.loads(line)
                    except Exception:
                        continue
                    kind = ev.get("event")
                    if kind == "FRAME":
                        i = int(ev["frame_index"])
                        fp = os.path.join(out, ev["scene_id"], f"live_{i:02d}.json")
                        if os.path.exists(fp):
                            with open(fp) as lf:
                                frame = json.load(lf)
                            frame["type"] = "frame"
                            frame["received_at"] = time.time()
                            frame["event"] = ev
                            STATE["last_frame"] = frame
                            STATE["last_frame_at"] = time.time()
                            STATE["scene"] = ev["scene_id"]
                            await broadcast(frame)
                    elif kind in ("LOADING_WORLD", "SCENE_COMPLETE", "SCENE_FAILED", "READBACK",
                                  "COMPLETE", "PARTIAL", "READY"):
                        STATE["status"] = kind if kind not in ("READY",) else "READY"
                        if "scene_id" in ev:
                            STATE["scene"] = ev["scene_id"]
                        if kind == "LOADING_WORLD":
                            STATE["status"] = "LOADING_WORLD"
                        if kind == "SCENE_COMPLETE":
                            STATE["status"] = "LOADING_WORLD"
                        if kind == "READBACK":
                            STATE["readback"] = ev.get("status")
                        if kind in ("COMPLETE", "PARTIAL"):
                            STATE["status"] = kind
                        await broadcast(status_payload({"event": ev}))
        if STATE["proc"] and STATE["proc"].poll() is not None:
            rc = STATE["proc"].returncode
            if STATE["status"] not in ("COMPLETE", "PARTIAL"):
                STATE["status"] = "COMPLETE" if rc == 0 else "PARTIAL"
            await broadcast(status_payload({"event": "PROCESS_EXIT", "returncode": rc}))
            return
        await asyncio.sleep(0.1)


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=300)
    await ws.prepare(request)
    CLIENTS.add(ws)
    with open("/tmp/p3_stream_debug.log", "a") as dbg:
        dbg.write("WS_OPEN\n")
    await ws.send_str(json.dumps(status_payload({"event": "HELLO",
                                                "replay": STATE["status"] in ("COMPLETE", "PARTIAL")})))
    if STATE["last_frame"] and STATE["status"] in ("COMPLETE", "PARTIAL"):
        await ws.send_str(json.dumps(STATE["last_frame"]))
    try:
        await stream_ws(ws)
    except Exception as exc:
        with open("/tmp/p3_stream_debug.log", "a") as dbg:
            dbg.write(f"WS_EXC {exc!r}\n")
    finally:
        with open("/tmp/p3_stream_debug.log", "a") as dbg:
            dbg.write(f"WS_RETURN closed={ws.closed}\n")
        CLIENTS.discard(ws)
    return ws


def _apply_event(ev):
    kind = ev.get("event")
    if kind == "LOADING_WORLD":
        STATE["status"] = "LOADING_WORLD"
        STATE["scene"] = ev.get("scene_id")
    elif kind == "SCENE_COMPLETE":
        STATE["status"] = "LOADING_WORLD"
        STATE["scene"] = ev.get("scene_id")
    elif kind == "READBACK":
        STATE["readback"] = ev.get("status")
    elif kind in ("COMPLETE", "PARTIAL"):
        STATE["status"] = kind
    elif kind == "SCENE_FAILED":
        STATE["error"] = ev.get("error")
        STATE["status"] = "PARTIAL"


async def stream_ws(ws):
    offset = 0
    sent_frames = set()
    last_out = None
    done = False
    seq = 0
    while not ws.closed:
        out = STATE["out"]
        if out != last_out:
            last_out = out
            offset = 0
            sent_frames.clear()
            done = False
        if out:
            events = os.path.join(out, "run_events.jsonl")
            if os.path.exists(events):
                with open(events, "r") as f:
                    f.seek(offset)
                    while True:
                        line = f.readline()
                        if not line:
                            break
                        offset = f.tell()
                        try:
                            ev = json.loads(line)
                        except Exception:
                            continue
                        if ev.get("event") == "FRAME":
                            i = int(ev["frame_index"])
                            key = (ev.get("scene_id"), i)
                            fp = os.path.join(out, ev["scene_id"], f"live_{i:02d}.json")
                            if key not in sent_frames and os.path.exists(fp):
                                with open(fp) as lf:
                                    frame = json.load(lf)
                                cat = _catalog()
                                scene = next((s for s in cat.get("scenes", [])
                                              if s["scene_id"] == ev["scene_id"]), {})
                                seq += 1
                                frame.update({"type": "frame", "received_at": time.time(),
                                              "event": ev, "run_id": STATE["run_id"],
                                              "server_seq": seq,
                                              "frame_uid": f"{STATE['run_id']}/{ev['scene_id']}/{i:02d}",
                                              "sensor_pose": scene.get("sensor_pose"),
                                              "pose_provenance": f"{SCENES}#{ev['scene_id']}"})
                                STATE["last_frame"] = frame
                                STATE["last_frame_at"] = time.time()
                                STATE["scene"] = ev["scene_id"]
                                await ws.send_str(json.dumps(frame))
                                sent_frames.add(key)
                        else:
                            _apply_event(ev)
                            if ev.get("event") in ("LOADING_WORLD", "SCENE_COMPLETE",
                                                   "READBACK", "SCENE_FAILED", "COMPLETE", "PARTIAL"):
                                await ws.send_str(json.dumps(status_payload({"event": ev})))
            if STATE["proc"] and STATE["proc"].poll() is not None and not done:
                rc = STATE["proc"].returncode
                if STATE["status"] not in ("COMPLETE", "PARTIAL"):
                    STATE["status"] = "COMPLETE" if rc == 0 else "PARTIAL"
                await ws.send_str(json.dumps(status_payload({"event": "PROCESS_EXIT",
                                                            "returncode": rc})))
                STATE["proc"] = None
                done = True
        await asyncio.sleep(0.1)
    with open("/tmp/p3_stream_debug.log", "a") as dbg:
        dbg.write(f"STREAM_CLOSED code={ws.close_code} reason={ws.exception()}\n")


async def on_shutdown(app):
    if STATE["proc"] and STATE["proc"].poll() is None:
        try:
            os.killpg(os.getpgid(STATE["proc"].pid), signal.SIGTERM)
        except Exception:
            pass
    if STATE["monitor"]:
        STATE["monitor"].cancel()


def load_latest():
    base = os.path.join(ROOT, "outputs", "industrial_capture")
    if not os.path.isdir(base):
        return
    for name in sorted(os.listdir(base), reverse=True):
        out = os.path.join(base, name)
        if not os.path.exists(os.path.join(out, "summary.json")):
            continue
        STATE["out"] = out
        STATE["run_id"] = name
        sync_final()
        frames = []
        for scene in ("sceneB", "sceneA"):
            for i in range(4, -1, -1):
                fp = os.path.join(out, scene, f"live_{i:02d}.json")
                if os.path.exists(fp):
                    frames.append((os.path.getmtime(fp), fp))
        if frames:
            with open(max(frames)[1]) as f:
                fr = json.load(f)
            fr["type"] = "frame"
            fr["received_at"] = time.time()
            STATE["last_frame"] = fr
            STATE["last_frame_at"] = time.time()
            STATE["scene"] = fr.get("scene_id")
        return


async def semantic_page(request):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "semantic_map.html"))


async def api_semantic_map(request):
    import numpy as np
    npz_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "outputs", "inspection_inference", "labels.npz")
    if not os.path.exists(npz_path):
        return web.json_response({"error": "labels.npz missing"}, status=404)
    d = np.load(npz_path)
    pts = d["points"].astype("float32")
    lab = d["labels"].astype("int32")
    conf = d["confidence"].astype("float32") if "confidence" in d else np.ones(len(pts), "float32")
    step = max(1, len(pts) // 20000)
    pts, lab, conf = pts[::step], lab[::step], conf[::step]
    payload = {
        "source": "outputs/inspection_inference/labels.npz",
        "model": "inspection_ckpt",
        "model_state": "DOMAIN_UNVERIFIED_PREDICTION",
        "class_mapping": "UNVERIFIED",
        "metrics": {"holdout_OA": 0.9549, "holdout_mIoU": 0.8265, "holdout_scenes": 55},
        "reference_state": "UNVERIFIED_REFERENCE",
        "n_total": int(len(d["points"])), "n_served": int(len(pts)), "stride": int(step),
        "points": pts.round(3).tolist(),
        "labels": lab.tolist(),
        "confidence": conf.round(3).tolist(),
    }
    return web.json_response(payload)


async def nav_common_js(request):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "nav_common.js"))


async def nav_common_css(request):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "nav_common.css"))



async def storage_page(request):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "storage.html"))


async def _ds_call(fn, *args, **kwargs):
    import asyncio
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: fn(*args, **kwargs))


async def api_data_overview(request):
    from d2_03 import data_service as ds
    return web.json_response(await _ds_call(ds.overview))


async def api_data_experiments(request):
    from d2_03 import data_service as ds
    return web.json_response(await _ds_call(ds.list_experiments))


async def api_data_assets(request):
    from d2_03 import data_service as ds
    kind = request.query.get("kind", "all")
    def build():
        items = ds.registry()["items"]
        if kind in ("bag", "tsfile", "pcd"):
            items = [a for a in items if a["kind"] == kind]
        return {"ok": True, "version": ds._VERSION, "source": "registry",
                "quality": "live filesystem scan", "error": None, "frame": "mixed",
                "data": {"items": items, "count": len(items)}}
    return web.json_response(await _ds_call(build))


async def api_data_bag(request):
    from d2_03 import data_service as ds
    aid = request.query.get("asset_id", "")
    return web.json_response(await _ds_call(ds.bag_info, aid))


async def api_data_tsfile(request):
    from d2_03 import data_service as ds
    aid = request.query.get("asset_id", "")
    off = int(request.query.get("offset", 0)); lim = int(request.query.get("limit", 5))
    return web.json_response(await _ds_call(ds.tsfile_info, aid, off, lim))


async def api_data_pcd(request):
    from d2_03 import data_service as ds
    aid = request.query.get("asset_id", "")
    return web.json_response(await _ds_call(ds.pcd_info, aid))


async def api_data_integrity(request):
    from d2_03 import data_service as ds
    aid = request.query.get("asset_id", "")
    return web.json_response(await _ds_call(ds.verify_integrity, aid))


async def api_data_provenance(request):
    from d2_03 import data_service as ds
    return web.json_response(await _ds_call(ds.provenance))



_AGENT_TASKS = {}
_AGENT_RUNTIMES = {}


async def agent_page(request):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent.html"))


async def api_agent_status(request):
    from d2_03.agent_harness import model_status
    tid = request.query.get("task_id")
    if tid and tid in _AGENT_TASKS:
        return web.json_response({"ok": True, "data": _AGENT_TASKS[tid], "error": None})
    return web.json_response({"ok": True, "data": model_status(), "error": None})


async def api_agent_history(request):
    items = [{"task_id": k, "task": v["task"], "state": v["state"],
              "steps": len(v.get("steps") or [])} for k, v in list(_AGENT_TASKS.items())[-20:]]
    return web.json_response({"ok": True, "data": {"items": items}, "error": None})


async def api_agent_run(request):
    import asyncio, uuid
    from d2_03.agent_harness import AgentRuntime, SimulatedModel, OpenAICompatModel
    body = await request.json()
    task = (body.get("task") or "").strip()
    if not task:
        return web.json_response({"ok": False, "error": "empty_task"})
    real = OpenAICompatModel.from_env()
    _cfg = _load_profile(body.get("profile", "owner"))
    if not real and _cfg.get("api_key") and _cfg.get("base_url") and _cfg.get("model"):
        real = OpenAICompatModel(_cfg["base_url"], _cfg["model"], _cfg["api_key"],
                                 timeout=int(_cfg["timeout"]))
    model = real if (body.get("use_real") and real) else SimulatedModel()
    tid = "task-" + uuid.uuid4().hex[:8]
    _AGENT_TASKS[tid] = {"task_id": tid, "task": task, "state": "RUNNING", "steps": [],
                         "model": getattr(model, "name", "?"), "elapsed_s": 0,
                         "tokens": 0, "final": None}
    rt = AgentRuntime(model, max_steps=int(body.get("max_steps", 8)),
                      time_budget=int(body.get("time_budget", 120)),
                      token_budget=int(body.get("token_budget", 20000)))
    _AGENT_RUNTIMES[tid] = rt

    def work():
        return rt.run(task, {"defaults": {"asset_id": body.get("asset_id") or
                                          "bag:outputs/d2_02b_3runs_20261128T022806Z/run1/flight.bag"}})

    async def runner():
        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(None, work)
        res["task_id"] = tid
        res["state"] = "DONE" if res.get("final", {}).get("type") == "final" else "DEGRADED"
        _AGENT_TASKS[tid] = res

    asyncio.create_task(runner())
    return web.json_response({"ok": True, "data": {"task_id": tid, "state": "RUNNING"}})


async def api_agent_cancel(request):
    body = await request.json()
    tid = body.get("task_id")
    rt = _AGENT_RUNTIMES.get(tid)
    if rt:
        rt.cancel()
        return web.json_response({"ok": True, "data": {"task_id": tid, "cancelled": True}})
    return web.json_response({"ok": False, "error": "task_not_found"})



async def api_data_search(request):
    from d2_03 import data_query as q
    qp = request.query
    def run():
        return q.search_assets(kind=qp.get("kind", "all"), name=qp.get("name", ""),
                               path=qp.get("path", ""), experiment=qp.get("experiment", ""),
                               scene=qp.get("scene", ""), date_from=qp.get("date_from", ""),
                               date_to=qp.get("date_to", ""), sort=qp.get("sort", "mtime_desc"),
                               page=int(qp.get("page", 1)), page_size=int(qp.get("page_size", 20)))
    return web.json_response(await _ds_call(run))


async def api_data_payload(request):
    from d2_03 import data_query as q
    return web.json_response(await _ds_call(lambda: {"ok": True, "data": q.payload_status(request.query.get("asset_id", "")), "error": None}))


async def api_data_frame(request):
    from d2_03 import data_query as q
    aid = request.query.get("asset_id", ""); idx = int(request.query.get("index", 0))
    return web.json_response(await _ds_call(lambda: q.frame_readback(aid, idx)))


async def api_data_bag_topic(request):
    from d2_03 import data_query as q
    qp = request.query
    return web.json_response(await _ds_call(lambda: q.bag_topic_time_query(
        qp.get("asset_id", ""), qp.get("topic", ""), qp.get("start") or None, qp.get("end") or None,
        int(qp.get("limit", 5)))))


async def api_data_tsfile_time(request):
    from d2_03 import data_query as q
    qp = request.query
    return web.json_response(await _ds_call(lambda: q.tsfile_time_query(
        qp.get("asset_id", ""), qp.get("start") or None, qp.get("end") or None,
        int(qp.get("page", 1)), int(qp.get("page_size", 10)), qp.get("unit", "sim"))))



_CFG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs")
_CFG_FILE = os.path.join(_CFG_DIR, "agent_config.json")
_SECRET_FILE = os.path.join(_CFG_DIR, ".agent_secret")
_TEST_CFG_FILE = os.path.join(_CFG_DIR, "agent_config.test.json")
_TEST_SECRET_FILE = os.path.join(_CFG_DIR, ".agent_secret.test")

_DEFAULTS = {"provider": "openai_compatible", "base_url": "", "model": "",
             "timeout": 60, "max_steps": 8, "token_budget": 20000,
             "last_test": None, "last_test_ok": None, "fc_verified": False}


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def _write_json(path, obj, mode=0o600):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=1)
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _load_profile(profile):
    """profile: 'owner' (persistent) | 'test' (isolated, disposable)"""
    if profile == "test":
        cfg, sec = _read_json(_TEST_CFG_FILE), _read_json(_TEST_SECRET_FILE)
    else:
        cfg, sec = _read_json(_CFG_FILE), _read_json(_SECRET_FILE)
    out = dict(_DEFAULTS)
    out.update({k: v for k, v in cfg.items() if k in _DEFAULTS})
    out["api_key"] = sec.get("api_key", "")
    return out


def _save_profile(profile, cfg):
    path = _TEST_CFG_FILE if profile == "test" else _CFG_FILE
    spath = _TEST_SECRET_FILE if profile == "test" else _SECRET_FILE
    _write_json(path, {k: cfg[k] for k in _DEFAULTS})
    if cfg.get("api_key"):
        _write_json(spath, {"api_key": cfg["api_key"]})


def _sanitize_config(c, profile="owner"):
    configured = bool(c["base_url"] and c["model"])
    key_set = bool(c.get("api_key"))
    if not configured or not key_set:
        state = "UNCONFIGURED"
    elif c.get("fc_verified"):
        state = "FC_VERIFIED"
    elif c.get("last_test_ok"):
        state = "CONNECTED"
    elif c.get("last_test_ok") is False:
        state = "CONNECTION_ERROR"
    else:
        state = "CONFIGURED_UNTESTED"
    return {"provider": c["provider"], "base_url": c["base_url"], "model": c["model"],
            "timeout": c["timeout"], "max_steps": c["max_steps"],
            "token_budget": c["token_budget"], "api_key_set": key_set,
            "mode": "real" if (configured and key_set) else "simulated",
            "state": state, "last_test": c.get("last_test"),
            "last_test_ok": c.get("last_test_ok"), "fc_verified": bool(c.get("fc_verified")),
            "profile": profile}


async def api_agent_config(request):
    profile = request.query.get("profile", "owner")
    if request.method == "GET":
        c = _load_profile(profile)
        return web.json_response({"ok": True, "data": _sanitize_config(c, profile), "error": None})
    body = await request.json()
    profile = body.get("profile", "owner")
    if profile not in ("owner", "test"):
        return web.json_response({"ok": False, "error": "invalid_profile"})
    c = _load_profile(profile)
    if body.get("clear_all"):
        c = dict(_DEFAULTS); c["api_key"] = ""
        for pth in ((_CFG_FILE, _SECRET_FILE) if profile == "owner" else (_TEST_CFG_FILE, _TEST_SECRET_FILE)):
            try:
                os.unlink(pth)
            except OSError:
                pass
        return web.json_response({"ok": True, "data": _sanitize_config(c, profile), "error": None})
    for k in ("provider", "base_url", "model", "timeout", "max_steps", "token_budget"):
        if k in body and body[k] not in (None, ""):
            c[k] = body[k]
    if body.get("base_url") == "":
        c["base_url"] = ""
    if body.get("model") == "":
        c["model"] = ""
    if body.get("api_key"):
        c["api_key"] = str(body["api_key"])
    if body.get("clear_key"):
        c["api_key"] = ""
    # config changed -> previous test result no longer valid
    c["last_test"] = None; c["last_test_ok"] = None; c["fc_verified"] = False
    _save_profile(profile, c)
    return web.json_response({"ok": True, "data": _sanitize_config(c, profile), "error": None})


async def api_agent_test_connection(request):
    import time as _t
    from d2_03.agent_harness import OpenAICompatModel
    try:
        body = await request.json()
    except Exception:
        body = {}
    profile = body.get("profile") or request.query.get("profile", "owner")
    if profile not in ("owner", "test"):
        return web.json_response({"ok": False, "error": "invalid_profile"})
    c = _load_profile(profile)
    if not (c["base_url"] and c["model"] and c["api_key"]):
        c["last_test"] = None; c["last_test_ok"] = False; c["fc_verified"] = False
        _save_profile(profile, c)
        return web.json_response({"ok": False, "error": "model_not_configured",
                                  "data": {"mode": "simulated", "profile": profile}})
    mdl = OpenAICompatModel(c["base_url"], c["model"], c["api_key"], timeout=int(c["timeout"]))
    t0 = _t.time()
    try:
        out = mdl.generate([{"role": "user", "content": "ping"}], [])
        # Function Calling 能力核验：端点必须真正返回 tool_call
        fc = out.get("type") == "tool_call"
        c["last_test"] = _t.time(); c["last_test_ok"] = True; c["fc_verified"] = fc
        _save_profile(profile, c)
        return web.json_response({"ok": True, "data": {
            "latency_s": round(_t.time() - t0, 3), "reply_type": out.get("type"),
            "function_calling": fc, "model": c["model"], "tokens": mdl.tokens,
            "profile": profile}, "error": None})
    except Exception as e:
        c["last_test"] = _t.time(); c["last_test_ok"] = False; c["fc_verified"] = False
        _save_profile(profile, c)
        return web.json_response({"ok": False, "error": "%s: %s" % (type(e).__name__, e),
                                  "data": {"latency_s": round(_t.time() - t0, 3), "profile": profile}})



async def preview_page(request):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.html"))


async def api_data_frame_points(request):
    from d2_03 import frame_decode as F
    qp = request.query
    aid = qp.get("asset_id", ""); idx = int(qp.get("index", 0))
    maxp = int(qp.get("max_points", 60000))
    return web.json_response(await _ds_call(F.frame_points_tsfile, aid, idx, maxp))


async def api_data_frame_bag(request):
    from d2_03 import frame_decode as F
    qp = request.query
    aid = qp.get("asset_id", ""); idx = int(qp.get("index", 0))
    maxp = int(qp.get("max_points", 60000))
    topic = qp.get("topic", "/iris_0/velodyne_points")
    return web.json_response(await _ds_call(F.frame_points_bag, aid, topic, idx, maxp))


def main():
    import p3_web.draft_store as draft_store
    draft_store.init()
    load_latest()
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/semantic", semantic_page)
    app.router.add_get("/nav_common.js", nav_common_js)
    app.router.add_get("/nav_common.css", nav_common_css)
    app.router.add_get("/storage", storage_page)
    app.router.add_get("/api/data/overview", api_data_overview)
    app.router.add_get("/api/data/experiments", api_data_experiments)
    app.router.add_get("/api/data/assets", api_data_assets)
    app.router.add_get("/api/data/bag", api_data_bag)
    app.router.add_get("/api/data/tsfile", api_data_tsfile)
    app.router.add_get("/api/data/pcd", api_data_pcd)
    app.router.add_get("/api/data/integrity", api_data_integrity)
    app.router.add_get("/api/data/provenance", api_data_provenance)
    app.router.add_get("/api/data/search", api_data_search)
    app.router.add_get("/api/data/payload", api_data_payload)
    app.router.add_get("/api/data/frame", api_data_frame)
    app.router.add_get("/api/data/bag_topic", api_data_bag_topic)
    app.router.add_get("/api/data/tsfile_time", api_data_tsfile_time)
    app.router.add_get("/preview", preview_page)
    app.router.add_get("/api/data/frame_points", api_data_frame_points)
    app.router.add_get("/api/data/frame_bag", api_data_frame_bag)
    app.router.add_get("/agent", agent_page)
    app.router.add_get("/api/agent/status", api_agent_status)
    app.router.add_get("/api/agent/history", api_agent_history)
    app.router.add_post("/api/agent/run", api_agent_run)
    app.router.add_post("/api/agent/cancel", api_agent_cancel)
    app.router.add_get("/api/agent/config", api_agent_config)
    app.router.add_post("/api/agent/config", api_agent_config)
    app.router.add_post("/api/agent/test_connection", api_agent_test_connection)
    app.router.add_get("/api/semantic/map", api_semantic_map)

    app.router.add_get("/capture04", capture04)
    app.router.add_get("/capture", capture12)
    app.router.add_get("/planning", planning12)
    app.router.add_get("/world_common.js", world_common)
    app.router.add_get("/world_renderer3d.js", world_renderer3d)
    app.router.add_get("/capture09", capture09)
    app.router.add_get("/api/cap11/rooms", api_cap11_rooms)
    app.router.add_get("/api/cap04/summary", api_cap04_summary)
    app.router.add_get("/api/cap04/cloud", api_cap04_cloud)
    app.router.add_get("/api/cap04/world", api_cap04_world)
    app.router.add_get("/api/cap05/mesh", api_cap05_mesh)
    app.router.add_get("/api/cap12/world", api_cap12_world)
    app.router.add_get("/api/cap05/plan", api_cap05_plan)
    app.router.add_get("/api/cap09/runs", api_cap09_runs)
    app.router.add_get("/api/cap09/cloud", api_cap09_cloud)
    app.router.add_get("/api/cap09/frame", api_cap09_frame)
    app.router.add_get("/api/cap09/timeline", api_cap09_timeline)
    app.router.add_get("/api/cap12/templates", api_cap12_templates)
    app.router.add_get("/api/cap12/auto", api_cap12_auto)
    app.router.add_get("/api/cap12/versions", api_cap12_versions)
    app.router.add_get("/api/cap12/drafts", api_cap12_drafts_list)
    app.router.add_post("/api/cap12/drafts", api_cap12_drafts_create)
    app.router.add_get("/api/cap12/drafts/{id}", api_cap12_drafts_get)
    app.router.add_put("/api/cap12/drafts/{id}", api_cap12_drafts_update)
    app.router.add_post("/api/cap12/drafts/{id}/restore", api_cap12_drafts_restore)
    app.router.add_post("/api/cap12/drafts/{id}/delete", api_cap12_drafts_delete)
    app.router.add_get("/api/cap04/frame", api_cap04_frame)
    app.router.add_post("/api/cap04/plan", api_cap04_plan)
    app.router.add_post("/api/cap05/replan", api_cap05_replan)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/scenes", api_scenes)
    app.router.add_get("/api/history", api_history)
    app.router.add_get("/api/frame", api_frame)
    app.router.add_post("/api/start", api_start)
    app.on_shutdown.append(on_shutdown)
    print(f"P3_WEB_LISTEN http://{HOST}:{PORT}")
    web.run_app(app, host=HOST, port=PORT, print=None)


if __name__ == "__main__":
    main()













