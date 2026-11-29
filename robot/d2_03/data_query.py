"""Extended data queries for the storage workbench: combined search, bag time query,
TsFile time range, external payload resolution and frame readback.

Design rules:
  * filter -> count -> paginate (never paginate before filtering)
  * no native TsFile offset query on the hot path (known segfault); use isolated
    full-table read + application filter
  * every value comes from the real files
"""
import json
import os
import subprocess
import sys
import zlib

ROOT = "/opt/uav-inspect-agent"
sys.path.insert(0, ROOT)

from d2_03 import data_service as ds  # noqa: E402

VERSION = "uav-data-query/1.0"


# --------------------------------------------------------------------------- helpers
def _kind_norm(k):
    k = (k or "").lower()
    if k in ("bag", "rosbag"):
        return "bag"
    if k in ("tsfile", "ts"):
        return "tsfile"
    if k in ("pcd",):
        return "pcd"
    return k


def all_assets():
    items = ds.registry()["items"]
    for a in items:
        a["kind"] = _kind_norm(a["kind"])
        a["name"] = os.path.basename(a["path"])
        a["rel"] = os.path.relpath(a["path"], ROOT)
        a["experiment"] = _experiment_of(a["rel"])
        a["scene"] = _scene_of(a["rel"])
        a["captured_at"] = _captured_at(a)
        a["captured_at_source"] = _captured_at_source(a)
    return items


def _experiment_of(rel):
    parts = rel.split("/")
    for p in parts:
        if p.startswith(("d2_", "joint", "offmap", "cap", "p3_full", "industrial")):
            return p
    return ""


def _scene_of(rel):
    import re
    m = re.search(r"(random\d+)", rel)
    return m.group(1) if m else ""


_TS_RE = None


def _captured_at(a):
    """Real capture time only when derivable; otherwise None (UI shows 未知)."""
    import re
    global _TS_RE
    if _TS_RE is None:
        _TS_RE = re.compile(r"(20\d{6}T\d{6}Z)")
    m = _TS_RE.search(a["rel"])
    if m:
        s = m.group(1)
        return "%s-%s-%sT%s:%s:%sZ" % (s[0:4], s[4:6], s[6:8], s[9:11], s[11:13], s[13:15])
    return None


def _captured_at_source(a):
    return "dir_timestamp" if _captured_at(a) else "unknown"


def _parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    s = s.replace("-", "").replace(":", "").replace("T", "").replace("Z", "")
    try:
        return s[:8]
    except Exception:
        return None


# --------------------------------------------------------------------------- search
def search_assets(kind="all", name="", path="", experiment="", scene="",
                  date_from="", date_to="", sort="mtime_desc",
                  page=1, page_size=20, with_integrity=False):
    items = all_assets()
    k = _kind_norm(kind)
    if k and k != "all":
        items = [a for a in items if a["kind"] == k]
    if name:
        n = name.lower()
        items = [a for a in items if n in a["name"].lower()]
    if path:
        p = path.lower()
        items = [a for a in items if p in a["rel"].lower()]
    if experiment:
        e = experiment.lower()
        items = [a for a in items if e in a["experiment"].lower()]
    if scene:
        s = scene.lower()
        items = [a for a in items if s in a["scene"].lower()]
    if date_from or date_to:
        df, dt = _parse_date(date_from), _parse_date(date_to)
        def keep(a):
            d = (a["captured_at"] or "")[:10].replace("-", "")
            if not d:
                return False
            if df and d < df:
                return False
            if dt and d > dt:
                return False
            return True
        items = [a for a in items if keep(a)]

    total = len(items)                      # count AFTER filtering
    rev = sort.endswith("_desc")
    key = {"mtime": lambda a: a["mtime"], "size": lambda a: a["size"],
           "name": lambda a: a["name"].lower()}.get(sort.split("_")[0], lambda a: a["mtime"])
    items = sorted(items, key=key, reverse=rev)

    page = max(1, int(page))
    page_size = min(200, max(1, int(page_size)))
    start = (page - 1) * page_size
    rows = items[start:start + page_size]   # paginate LAST
    out = [{"asset_id": a["asset_id"], "kind": a["kind"], "name": a["name"], "rel": a["rel"],
            "size": a["size"], "experiment": a["experiment"], "scene": a["scene"],
            "captured_at": a["captured_at"], "captured_at_source": a["captured_at_source"]}
           for a in rows]
    return {"ok": True, "version": VERSION, "source": "filesystem registry",
            "quality": "filter->count->paginate", "error": None, "frame": "mixed",
            "data": {"total": total, "page": page, "page_size": page_size,
                     "pages": (total + page_size - 1) // page_size, "items": out,
                     "filter": {"kind": k, "name": name, "path": path,
                                "experiment": experiment, "scene": scene,
                                "date_from": date_from, "date_to": date_to, "sort": sort}}}


# --------------------------------------------------------------------------- payload
def payload_status(asset_id):
    """Resolve the external point-cloud payload for a TsFile asset."""
    p, err = ds.resolve_asset(asset_id)
    if err:
        return {"status": "error", "reason": err}
    d = os.path.dirname(p)
    base = os.path.dirname(d)

    # 1) metadata written by the two-stage pipeline
    stage1 = os.path.join(base, "stage1", "stage1.json")
    frames_jsonl = os.path.join(base, "stage1", "frames.jsonl")
    meta = {}
    if os.path.exists(stage1):
        meta = json.load(open(stage1))

    # 2) candidate payload locations (controlled, inside the asset tree only)
    cands = [os.path.join(base, "stage1", "data.bin"),
             os.path.join(d, "data.bin"),
             os.path.join(base, "data.bin")]
    # 3) data_file value declared in frames.jsonl
    declared = None
    if os.path.exists(frames_jsonl):
        with open(frames_jsonl) as f:
            first = f.readline().strip()
        if first:
            try:
                declared = json.loads(first).get("data_file")
            except Exception:
                declared = None
            if declared:
                cands.insert(0, os.path.join(os.path.dirname(frames_jsonl), os.path.basename(declared)))

    found = next((c for c in cands if os.path.isfile(c)), None)
    res = {"asset_id": asset_id, "tsfile": os.path.relpath(p, ROOT),
           "index_size": os.path.getsize(p),
           "declared_data_file": declared,
           "checked": [os.path.relpath(c, ROOT) for c in cands]}
    if found:
        size = os.path.getsize(found)
        res.update({"status": "present", "payload_path": os.path.relpath(found, ROOT),
                    "payload_size": size, "total_size": res["index_size"] + size})
        if meta.get("data_bytes"):
            res["stage1_data_bytes"] = meta["data_bytes"]
            res["size_match"] = (meta["data_bytes"] == size)
        if os.path.exists(frames_jsonl):
            total = 0
            n = 0
            with open(frames_jsonl) as f:
                for line in f:
                    if line.strip():
                        j = json.loads(line)
                        total += int(j.get("data_stored_size") or 0)
                        n += 1
            res["frames"] = n
            res["offset_length_sum"] = total
            res["offsets_consistent"] = (total == size)
        res["sha256_verified"] = _verify_payload_sha(found, frames_jsonl, meta)
    elif meta:
        res.update({"status": "missing", "reason": "stage1 metadata present but data.bin not found"})
    else:
        res.update({"status": "unverified",
                    "reason": "no external payload metadata; possibly embedded or legacy layout"})
    return res


def _verify_payload_sha(path, frames_jsonl, meta):
    """Verify single-frame payload sha256 from frames.jsonl (first frame only, cheap)."""
    if not os.path.exists(frames_jsonl):
        return None
    import hashlib
    with open(frames_jsonl) as f:
        first = f.readline().strip()
    if not first:
        return None
    j = json.loads(first)
    off, ln = int(j.get("data_offset") or 0), int(j.get("data_stored_size") or 0)
    with open(path, "rb") as f:
        f.seek(off)
        blob = f.read(ln)
    return hashlib.sha256(blob).hexdigest() == j.get("data_sha256")


def frame_readback(asset_id, index=0):
    """Read one frame's raw bytes and verify sha256 against frames.jsonl."""
    p, err = ds.resolve_asset(asset_id)
    if err:
        return {"ok": False, "error": err}
    d = os.path.dirname(p)
    base = os.path.dirname(d)
    frames_jsonl = os.path.join(base, "stage1", "frames.jsonl")
    if not os.path.exists(frames_jsonl):
        return {"ok": False, "error": "frames_index_missing"}
    rows = []
    with open(frames_jsonl) as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    if index < 0 or index >= len(rows):
        return {"ok": False, "error": "frame_index_out_of_range", "frames": len(rows)}
    fr = rows[index]
    st = payload_status(asset_id)
    if st.get("status") != "present":
        return {"ok": False, "error": "payload_" + str(st.get("status")), "detail": st}
    path = os.path.join(ROOT, st["payload_path"])
    import hashlib
    with open(path, "rb") as f:
        f.seek(int(fr["data_offset"]))
        blob = f.read(int(fr["data_stored_size"]))
    sha = hashlib.sha256(blob).hexdigest()
    return {"ok": True, "frame_index": index, "frames_total": len(rows),
            "data_file": fr.get("data_file"), "data_offset": fr.get("data_offset"),
            "stored_size": fr.get("data_stored_size"),
            "original_size": fr.get("data_original_size"),
            "declared_sha256": fr.get("data_sha256"), "actual_sha256": sha,
            "sha256_match": sha == fr.get("data_sha256"),
            "point_fields": json.loads(fr.get("fields") or "[]"),
            "payload_path": st["payload_path"]}


# --------------------------------------------------------------------------- bag time
def bag_topic_time_query(asset_id, topic="", start=None, end=None, limit=5):
    p, err = ds.resolve_asset(asset_id)
    if err:
        return {"ok": False, "error": err}
    script = r'''
import json, sys
import rosbag
p, topic, start, end, limit = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
b = rosbag.Bag(p)
s = b.get_start_time(); e = b.get_end_time()
out = {"bag_start": s, "bag_end": e, "topic": topic or None,
       "query": {"start": start or None, "end": end or None}, "matched": 0, "samples": []}
if topic:
    info = b.get_type_and_topic_info()
    out["topics"] = {t: {"type": v.msg_type, "count": v.message_count,
                         "freq": round(v.frequency, 3) if v.frequency else None}
                     for t, v in info.topics.items()}
    lo = float(start) if start else s
    hi = float(end) if end else e
    import rospy
    for tp, msg, t in b.read_messages(topics=[topic],
                                      start_time=rospy.Time.from_sec(lo),
                                      end_time=rospy.Time.from_sec(hi)):
        tt = t.to_sec()
        out["matched"] += 1
        if len(out["samples"]) < limit:
            md = {"t": round(tt, 6)}
            if hasattr(msg, "header"):
                md["header_stamp"] = msg.header.stamp.to_sec()
                md["frame_id"] = msg.header.frame_id
            if hasattr(msg, "width"):
                md["width"] = msg.width; md["height"] = msg.height
                md["point_step"] = msg.point_step
                md["n_fields"] = len(msg.fields)
                md["fields"] = [f.name for f in msg.fields]
            out["samples"].append(md)
else:
    out["topics"] = {t: {"type": v.msg_type, "count": v.message_count,
                         "freq": round(v.frequency, 3) if v.frequency else None}
                     for t, v in b.get_type_and_topic_info().topics.items()}
b.close()
print(json.dumps(out))
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = "/opt/ros/noetic/lib/python3/dist-packages"
    r = subprocess.run(["/usr/bin/python3", "-c", script, p, topic,
                        str(start) if start else "", str(end) if end else "", str(limit)],
                       capture_output=True, text=True, timeout=300, env=env)
    try:
        data = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        return {"ok": False, "error": "bag_query_failed", "stderr": (r.stderr or "")[-300:]}
    data["asset_id"] = asset_id
    data["query_method"] = "rosbag read_messages with time filter (bag_manager-style)"
    return {"ok": True, "data": data, "source": asset_id,
            "version": VERSION, "frame": "rosbag", "error": None,
            "quality": "real bag time filter; header stamp shown separately from bag time"}


# --------------------------------------------------------------------------- tsfile time
def tsfile_time_query(asset_id, start=None, end=None, page=1, page_size=10, unit="sim"):
    p, err = ds.resolve_asset(asset_id)
    if err:
        return {"ok": False, "error": err}
    table = os.path.basename(os.path.dirname(p))
    from p2_tsfile.tsfile_subprocess_query import query_isolated
    r = query_isolated(p, table, 0, 100000, None, timeout=180)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "exit": r.get("exit")}
    rows = r["rows"]
    if not rows:
        return {"ok": True, "data": {"total": 0, "items": [], "times": {}},
                "source": asset_id, "version": VERSION, "frame": "tsfile", "error": None,
                "quality": "empty table"}
    # time column discovery: prefer timestamp-like columns
    keys = list(rows[0].keys())
    tcol = next((k for k in keys if "time" in k.lower()), keys[0])
    times = []
    for row in rows:
        try:
            times.append(float(row[tcol]))
        except Exception:
            times.append(None)
    valid = [t for t in times if t is not None]
    tmin, tmax = (min(valid), max(valid)) if valid else (None, None)
    lo = float(start) if start not in (None, "") else tmin
    hi = float(end) if end not in (None, "") else tmax
    if start not in (None, "") and end not in (None, "") and float(start) > float(end):
        return {"ok": False, "error": "invalid_time_range", "start": start, "end": end}
    sel = [(i, row) for i, (row, t) in enumerate(zip(rows, times))
           if t is not None and lo <= t <= hi]
    total = len(sel)
    page = max(1, int(page)); page_size = min(200, max(1, int(page_size)))
    window = sel[(page - 1) * page_size: page * page_size]
    return {"ok": True,
            "data": {"table": table, "time_column": tcol, "unit": unit,
                     "time_range": {"min": tmin, "max": tmax,
                                    "min_sim_s": round(tmin / 1e9, 3) if tmin and unit == "ns" else tmin,
                                    "max_sim_s": round(tmax / 1e9, 3) if tmax and unit == "ns" else tmax},
                     "query": {"start": lo, "end": hi}, "total": total,
                     "page": page, "page_size": page_size,
                     "pages": (total + page_size - 1) // page_size if total else 0,
                     "items": [{"index": i, **{k: w[k] for k in list(w)[:8]}} for i, w in window],
                     "query_method": "isolated full-table read + application filter",
                     "note": "native offset query avoided (known segfault)"},
            "source": asset_id, "version": VERSION, "frame": "tsfile", "error": None,
            "quality": "time range applied in application layer; original rows preserved"}
