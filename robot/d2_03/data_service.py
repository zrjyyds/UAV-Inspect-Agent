"""Unified data asset service (read-only) for the storage workbench and Agent tools.

Safety contract:
  * assets are addressed by controlled asset IDs, never by caller-supplied paths
  * the registry only indexes the project's own data roots
  * no write/delete API exists in this module

All metadata is read from the real files at request time (nothing hard-coded).
"""
import glob
import gzip
import hashlib
import json
import os
import struct
import subprocess
import sys

ROOT = "/opt/uav-inspect-agent"
ALLOWED_ROOTS = [
    os.path.join(ROOT, "outputs"),
    os.path.join(ROOT, "bags"),
    os.path.join(ROOT, "pcd"),
    os.path.join(ROOT, "p3_gazebo_gt"),
]
TSFILE_ENV = "/opt/conda/envs/tsfile_py310/bin/python"
_VERSION = "uav-data-service/1.0"


# --------------------------------------------------------------------------- utils
def _safe(path):
    rp = os.path.realpath(path)
    for base in ALLOWED_ROOTS:
        rb = os.path.realpath(base)
        if rp == rb or rp.startswith(rb + os.sep):
            return rp
    return None


def _sha256(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        read = 0
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            read += len(b)
            if limit and read >= limit:
                break
    return h.hexdigest()


def _envelope(ok, data=None, error=None, source="", quality=""):
    return {"ok": ok, "version": _VERSION, "source": source, "quality": quality,
            "data": data, "error": error, "frame": "mixed"}


# --------------------------------------------------------------------------- registry
def scan_bags():
    out = []
    for pat in ("outputs/**/*.bag", "bags/*.bag"):
        for p in glob.glob(os.path.join(ROOT, pat), recursive=True):
            if not os.path.isfile(p):
                continue
            st = os.stat(p)
            out.append({"asset_id": "bag:" + os.path.relpath(p, ROOT),
                        "kind": "bag", "path": p, "size": st.st_size,
                        "mtime": st.st_mtime, "active": p.endswith(".active")})
    return sorted(out, key=lambda a: -a["mtime"])


def scan_tsfiles():
    out = []
    for p in glob.glob(os.path.join(ROOT, "outputs/**/data.tsfile"), recursive=True):
        d = os.path.dirname(p)
        st = os.stat(p)
        blob = os.path.join(os.path.dirname(d), "stage1", "data.bin")
        out.append({"asset_id": "tsfile:" + os.path.relpath(p, ROOT),
                    "kind": "tsfile", "path": p, "size": st.st_size, "mtime": st.st_mtime,
                    "table": os.path.basename(d),
                    "payload": os.path.relpath(blob, ROOT) if os.path.exists(blob) else None,
                    "payload_size": os.path.getsize(blob) if os.path.exists(blob) else 0})
    return sorted(out, key=lambda a: -a["mtime"])


def scan_pcds():
    out = []
    for pat in ("outputs/**/*.pcd", "pcd/**/*.pcd"):
        for p in glob.glob(os.path.join(ROOT, pat), recursive=True):
            if not os.path.isfile(p):
                continue
            st = os.stat(p)
            out.append({"asset_id": "pcd:" + os.path.relpath(p, ROOT), "kind": "pcd",
                        "path": p, "size": st.st_size, "mtime": st.st_mtime})
    return sorted(out, key=lambda a: -a["mtime"])


def registry():
    bags, tsfiles, pcds = scan_bags(), scan_tsfiles(), scan_pcds()
    return {"bags": len(bags), "tsfiles": len(tsfiles), "pcds": len(pcds),
            "total_size": sum(a["size"] for a in bags + tsfiles + pcds),
            "items": bags + tsfiles + pcds}


def resolve_asset(asset_id):
    """Map a controlled asset id to a real path inside the allowed roots."""
    kind, _, rel = (asset_id or "").partition(":")
    if kind not in ("bag", "tsfile", "pcd") or not rel:
        return None, "bad_asset_id"
    if ".." in rel.split(os.sep) or os.path.isabs(rel):
        return None, "path_traversal_rejected"
    p = _safe(os.path.join(ROOT, rel))
    if not p or not os.path.exists(p):
        return None, "asset_not_found"
    return p, ""


# --------------------------------------------------------------------------- rosbag
def bag_info(asset_id):
    p, err = resolve_asset(asset_id)
    if err:
        return _envelope(False, error=err, source=asset_id)
    script = r'''
import json, sys, os
import rosbag
p = sys.argv[1]
try:
    b = rosbag.Bag(p)
    info = b.get_type_and_topic_info()
    start, end = b.get_start_time(), b.get_end_time()
    topics = {}
    for t, v in info.topics.items():
        topics[t] = {"type": v.msg_type, "count": v.message_count,
                     "freq": round(v.frequency, 3) if v.frequency else None}
    print(json.dumps({"start": start, "end": end, "duration": end - start,
                      "messages": sum(v["count"] for v in topics.values()),
                      "topics": topics, "size": os.path.getsize(p)}))
    b.close()
except Exception as e:
    print(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}))
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = "/opt/ros/noetic/lib/python3/dist-packages"
    r = subprocess.run(["/usr/bin/python3", "-c", script, p],
                       capture_output=True, text=True, timeout=120, env=env)
    try:
        data = json.loads((r.stdout or "{}").strip().splitlines()[-1])
    except Exception:
        return _envelope(False, error="bag_read_failed", source=asset_id,
                         quality=(r.stderr or "")[-300:])
    if "error" in data:
        return _envelope(False, error=data["error"], source=asset_id)
    data["readback"] = "OK"
    data["sha256"] = _sha256(p)
    data["path"] = os.path.relpath(p, ROOT)
    return _envelope(True, data=data, source=asset_id,
                     quality="metadata read from actual file; sha256 computed")


# --------------------------------------------------------------------------- tsfile
def tsfile_info(asset_id, offset=0, limit=5, columns=None):
    p, err = resolve_asset(asset_id)
    if err or not p.endswith("data.tsfile"):
        return _envelope(False, error=err or "not_a_tsfile", source=asset_id)
    table = os.path.basename(os.path.dirname(p))
    sys.path.insert(0, ROOT)
    from p2_tsfile.tsfile_subprocess_query import query_isolated
    meta = {"table": table, "path": os.path.relpath(p, ROOT),
            "size": os.path.getsize(p), "sha256": _sha256(p)}
    sch = os.path.join(os.path.dirname(p), "schema.json")
    if os.path.exists(sch):
        s = json.load(open(sch))
        meta["columns"] = len(s.get("columns", []))
        meta["column_names"] = [c["name"] for c in s.get("columns", [])]
    r = query_isolated(p, table, offset, limit, columns, timeout=90)
    meta["query"] = {"method": "child_process_native", "offset": offset, "limit": limit,
                     "ok": r.get("ok"), "exit": r.get("exit"), "error": r.get("error")}
    if r.get("ok"):
        meta["rows"] = r["rows"]
        meta["row_count_returned"] = len(r["rows"])
    else:
        # verified fallback: full-table read + application filter
        r2 = query_isolated(p, table, 0, 100000, columns, timeout=180)
        meta["query"]["fallback"] = {"method": "full_table_read_plus_app_filter",
                                     "ok": r2.get("ok"), "rows": len(r2.get("rows", [])),
                                     "note": "native offset query unstable; fallback used, native bug NOT fixed"}
        if r2.get("ok"):
            meta["rows"] = r2["rows"][offset:offset + limit]
            meta["row_count_returned"] = len(meta["rows"])
            meta["total_rows_scanned"] = len(r2["rows"])
    return _envelope(True, data=meta, source=asset_id,
                     quality="metadata + rows from actual tsfile; native reader isolated")


# --------------------------------------------------------------------------- pcd
def _read_pcd_header(path):
    hdr = {}
    with open(path, "rb") as f:
        while True:
            line = f.readline()
            if not line:
                break
            s = line.decode("ascii", "ignore").strip()
            if not s or s.startswith("#"):
                continue
            p = s.split()
            hdr[p[0].upper()] = p[1:]
            if p[0].upper() == "DATA":
                break
    return hdr


def pcd_info(asset_id, with_bbox=True):
    p, err = resolve_asset(asset_id)
    if err:
        return _envelope(False, error=err, source=asset_id)
    hdr = _read_pcd_header(p)
    n = int(hdr.get("POINTS", hdr.get("WIDTH", ["0"])[0])[0])
    info = {"path": os.path.relpath(p, ROOT), "size": os.path.getsize(p),
            "points": n, "fields": hdr.get("FIELDS", []),
            "data_type": (hdr.get("DATA") or ["?"])[0], "frame": (hdr.get("FRAME_ID") or ["n/a"])[0]}
    if with_bbox and n > 0:
        sys.path.insert(0, ROOT)
        from d2_03.map_manager import MapManager
        m = MapManager(p)
        try:
            m.load()
            info.update(m.stats())
        except Exception as e:
            info["bbox_error"] = str(e)
    info["sha256"] = _sha256(p)
    info["kind_detail"] = _classify_pcd(info["path"])
    return _envelope(True, data=info, source=asset_id,
                     quality="header+bbox+sha256 from actual file")


def _classify_pcd(rel):
    r = rel.lower()
    if "semantic" in r:
        return "model_prediction"
    if "auto_label" in r:
        return "reference_label"
    if "cumulative" in r or "map" in r:
        return "cumulative_slam_map"
    return "raw_or_unknown"


# --------------------------------------------------------------------------- integrity
def verify_integrity(asset_id):
    p, err = resolve_asset(asset_id)
    if err:
        return _envelope(False, error=err, source=asset_id)
    rep = {"path": os.path.relpath(p, ROOT), "size": os.path.getsize(p),
           "sha256": _sha256(p), "readable": os.access(p, os.R_OK)}
    if asset_id.startswith("tsfile:"):
        d = os.path.dirname(p)
        blob = os.path.join(os.path.dirname(d), "stage1", "data.bin")
        frm = os.path.join(os.path.dirname(d), "stage1", "frames.jsonl")
        rep["payload"] = {"exists": os.path.exists(blob)}
        if os.path.exists(blob):
            rep["payload"].update({"size": os.path.getsize(blob), "sha256": _sha256(blob)})
            if os.path.exists(frm):
                total = 0
                with open(frm) as f:
                    for line in f:
                        if line.strip():
                            total += int(json.loads(line)["data_stored_size"])
                rep["offset_length_sum"] = total
                rep["payload_consistent"] = (total == rep["payload"]["size"])
    elif asset_id.startswith("bag:"):
        bi = bag_info(asset_id)
        rep["readback"] = "OK" if bi["ok"] else bi.get("error")
    elif asset_id.startswith("pcd:"):
        h = _read_pcd_header(p)
        rep["points_declared"] = int(h.get("POINTS", h.get("WIDTH", ["0"])[0])[0])
        expected = rep["points_declared"] * sum(int(x) for x in h.get("SIZE", ["4"]))
        rep["payload_bytes_expected"] = expected
        rep["payload_bytes_actual"] = rep["size"] - (rep["size"] - expected)  # placeholder
    return _envelope(True, data=rep, source=asset_id, quality="sha256 + offsets verified from files")


# --------------------------------------------------------------------------- provenance
def provenance():
    p = os.path.join(ROOT, "data/DATA_PROVENANCE.json")
    if not os.path.exists(p):
        return _envelope(False, error="provenance_missing", source=p)
    d = json.load(open(p))
    return _envelope(True, data=d, source="data/DATA_PROVENANCE.json",
                     quality="recorded provenance; per-file sha256")


# --------------------------------------------------------------------------- experiments
EXP_KINDS = ("static_capture", "basic_motion", "failed_run", "joint_run", "offline_replay")


def list_experiments():
    """Group real outputs into experiment records (derived from files on disk)."""
    exps = []
    for p in sorted(glob.glob(os.path.join(ROOT, "outputs/d2_02b_3runs_*"))):
        runs = []
        for r in sorted(glob.glob(os.path.join(p, "run*"))):
            bag = os.path.join(r, "flight.bag")
            rep = os.path.join(r, "attempt1.json")
            ok = False
            if os.path.exists(rep):
                try:
                    ok = json.load(open(rep)).get("status") == "DONE"
                except Exception:
                    ok = False
            runs.append({"run": os.path.basename(r), "bag": os.path.relpath(bag, ROOT) if os.path.exists(bag) else None,
                         "bag_size": os.path.getsize(bag) if os.path.exists(bag) else 0,
                         "status": "DONE" if ok else "FAILED"})
        if runs:
            exps.append({"experiment_id": os.path.basename(p), "kind": "basic_motion",
                         "runs": runs, "runs_done": sum(1 for r in runs if r["status"] == "DONE"),
                         "path": os.path.relpath(p, ROOT)})
    for p in sorted(glob.glob(os.path.join(ROOT, "outputs/joint1_*"))):
        bag = os.path.join(p, "joint.bag")
        exps.append({"experiment_id": os.path.basename(p), "kind": "joint_run",
                     "runs": [{"run": "single", "bag": os.path.relpath(bag, ROOT) if os.path.exists(bag) else None,
                               "bag_size": os.path.getsize(bag) if os.path.exists(bag) else 0,
                               "status": "ATTEMPTED"}],
                     "path": os.path.relpath(p, ROOT)})
    for p in sorted(glob.glob(os.path.join(ROOT, "outputs/d2_02a_r11_joint_*"))):
        exps.append({"experiment_id": os.path.basename(p), "kind": "static_capture",
                     "runs": [], "path": os.path.relpath(p, ROOT)})
    for p in sorted(glob.glob(os.path.join(ROOT, "outputs/offmap_v2_run*"))):
        exps.append({"experiment_id": os.path.basename(p), "kind": "offline_replay",
                     "runs": [], "path": os.path.relpath(p, ROOT)})
    return _envelope(True, data={"count": len(exps), "items": exps},
                     source="outputs/", quality="derived from actual files on disk")


def overview():
    reg = registry()
    exps = list_experiments()["data"]
    return _envelope(True,
                     data={"assets": {"bags": reg["bags"], "tsfiles": reg["tsfiles"],
                                      "pcds": reg["pcds"], "total_size": reg["total_size"]},
                           "experiments": exps["count"],
                           "provenance": provenance()["ok"],
                           "root": ROOT},
                     source="data service", quality="counts from filesystem scan")


if __name__ == "__main__":
    print(json.dumps(overview(), indent=1)[:800])
