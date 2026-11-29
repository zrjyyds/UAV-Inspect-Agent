
import argparse
import gzip
import json
import os
from typing import Any, Dict

import rosbag
from tsfile import TsFileReader

from .common import fields_json, pointcloud_meta, serialize_message, sha256_bytes, stamp_ns, clock_ns


def source_records(bag_path: str):
    out = {}
    with rosbag.Bag(bag_path, "r") as bag:
        types = {t: d.msg_type for t, d in bag.get_type_and_topic_info().topics.items()}
        order = 0
        for topic, msg, _t in bag.read_messages():
            if types[topic] == "sensor_msgs/PointCloud2":
                src_ns = stamp_ns(msg.header)
            elif types[topic] == "rosgraph_msgs/Clock":
                src_ns = clock_ns(msg)
            elif types[topic] == "tf2_msgs/TFMessage":
                src_ns = stamp_ns(msg.transforms[0].header) if msg.transforms else 0
            else:
                src_ns = stamp_ns(msg.header) if hasattr(msg, "header") else 0
            out.setdefault(topic, []).append({
                "order": order, "stamp_ns": src_ns, "type": types[topic],
                "raw": serialize_message(msg), "msg": msg,
            })
            order += 1
    return out


def compare(bag_path: str, out_dir: str) -> Dict[str, Any]:
    src = source_records(bag_path)
    with open(os.path.join(out_dir, "manifest.json")) as mf:
        manifest = json.load(mf)
    report = {"topics": {}, "total_source": 0, "total_read": 0, "total_mismatch": 0,
              "source_bag_sha256": manifest["source_sha256"], "time_semantics": manifest["tsfile_time_semantics"]}
    for topic, items in src.items():
        tdir = os.path.join(out_dir, topic.strip("/").replace("/", "_"))
        with open(os.path.join(tdir, "schema.json")) as sf:
            schema = json.load(sf)
        table = schema["table_name"]
        cols = [c["name"] for c in schema["columns"] if c["category"] != "TIME"]
        reader = TsFileReader(os.path.join(tdir, "data.tsfile"))
        df = reader.query_table(table, cols).read_data_frame()
        reader.close()
        rows = df.to_dict("records")
        by_order = {int(r["bag_order"]): r for r in rows}
        mism = 0
        details = []
        for it in items:
            r = by_order.get(it["order"])
            if r is None:
                mism += 1
                details.append({"order": it["order"], "error": "missing row"})
                continue
            if int(r["source_stamp_ns"]) != it["stamp_ns"] or int(r["bag_order"]) != it["order"]:
                mism += 1
                details.append({"order": it["order"], "error": "stamp/order"})
                continue
            if it["type"] == "sensor_msgs/PointCloud2":
                m = pointcloud_meta(it["msg"])
                for k, v in m.items():
                    if r[k] != v:
                        mism += 1
                        details.append({"order": it["order"], "error": "meta " + k})
                        break
                if mism:
                    continue
                path = os.path.join(tdir, r["data_file"])
                with open(path, "rb") as f:
                    f.seek(int(r["data_offset"]))
                    stored = f.read(int(r["data_stored_size"]))
                try:
                    raw = gzip.decompress(stored)
                except Exception as exc:
                    mism += 1
                    details.append({"order": it["order"], "error": "gzip " + str(exc)})
                    continue
                if len(raw) != int(r["data_original_size"]) or sha256_bytes(raw) != r["data_sha256"] or raw != bytes(it["msg"].data):
                    mism += 1
                    details.append({"order": it["order"], "error": "pointcloud data"})
            else:
                raw = __import__("base64").b64decode(str(r["raw_msg_b64"]).encode("ascii"))
                if raw != it["raw"] or sha256_bytes(raw) != r["raw_sha256"]:
                    mism += 1
                    details.append({"order": it["order"], "error": "generic raw"})
        report["topics"][topic] = {
            "source_count": len(items), "readback_count": len(rows),
            "mismatch_count": mism, "details": details[:10],
        }
        report["total_source"] += len(items)
        report["total_read"] += len(rows)
        report["total_mismatch"] += mism
    report["status"] = "PASS" if report["total_mismatch"] == 0 and report["total_source"] == report["total_read"] else "FAIL"
    with open(os.path.join(out_dir, "readback_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, sort_keys=True)
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bag", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    r = compare(a.bag, a.out)
    print(json.dumps(r, indent=2))
    return 0 if r["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())


