
import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import time
from typing import Any, Dict, List

import rosbag
from tsfile import Tablet, TsFileTableWriter

from .common import (
    clock_ns, count_same_ms, fields_json, generic_schema, pointcloud_schema, schema_json,
    serialize_message, sha256_bytes, stamp_ns,
)

POINT_TYPES = {"sensor_msgs/PointCloud2"}


class TopicWriter:
    def __init__(self, out_dir: str, topic: str, msg_type: str, bag_order_start: int = 0) -> None:
        self.topic = topic
        self.msg_type = msg_type
        self.dir = os.path.join(out_dir, topic.strip("/").replace("/", "_") or "root")
        os.makedirs(self.dir, exist_ok=True)
        self.is_point = msg_type in POINT_TYPES
        self.schema = pointcloud_schema(topic) if self.is_point else generic_schema(topic)
        with open(os.path.join(self.dir, "schema.json"), "w", encoding="utf-8") as f:
            json.dump(schema_json(self.schema), f, indent=2, sort_keys=True)
        self.ts_path = os.path.join(self.dir, "data.tsfile")
        self.writer = TsFileTableWriter(self.ts_path, self.schema)
        self.field_cols = [c.column_name for c in self.schema.get_columns() if c.category.name == "FIELD"]
        self.types = [c.data_type for c in self.schema.get_columns() if c.category.name == "FIELD"]
        self.tablet = Tablet(self.field_cols, self.types, 2048)
        self.row = 0
        self.total = 0
        self.data_path = os.path.join(self.dir, "data.bin")
        self.data_fh = open(self.data_path, "wb") if self.is_point else None
        self.data_offset = 0
        self.rows: List[Dict[str, Any]] = []
        self.stamps: List[int] = []

    def add(self, msg, raw: bytes, source_ns: int, bag_order: int) -> None:
        if self.is_point:
            meta = {
                "header_seq": int(msg.header.seq),
                "header_stamp_secs": int(msg.header.stamp.secs),
                "header_stamp_nsecs": int(msg.header.stamp.nsecs),
                "header_frame_id": str(msg.header.frame_id),
                "height": int(msg.height),
                "width": int(msg.width),
                "fields": fields_json(msg),
                "is_bigendian": 1 if msg.is_bigendian else 0,
                "point_step": int(msg.point_step),
                "row_step": int(msg.row_step),
                "is_dense": 1 if msg.is_dense else 0,
            }
            data = bytes(msg.data)
            stored = gzip.compress(data, 6)
            offset = self.data_offset
            self.data_fh.write(stored)
            self.data_fh.flush()
            self.data_offset += len(stored)
            row = {
                "source_stamp_ns": source_ns, "bag_order": bag_order,
                "msg_type": self.msg_type, **meta,
                "data_file": "data.bin", "data_offset": offset,
                "data_stored_size": len(stored), "data_original_size": len(data),
                "data_sha256": sha256_bytes(data),
            }
        else:
            row = {
                "source_stamp_ns": source_ns, "bag_order": bag_order,
                "msg_type": self.msg_type, "raw_len": len(raw),
                "raw_sha256": sha256_bytes(raw),
                "raw_msg_b64": __import__("base64").b64encode(raw).decode("ascii"),
            }
        self.tablet.add_timestamp(self.row, bag_order)
        for name in self.field_cols:
            self.tablet.add_value_by_name(name, self.row, row[name])
        self.row += 1
        self.total += 1
        self.rows.append(row)
        self.stamps.append(source_ns)
        if self.row >= 2048:
            self.flush()

    def flush(self) -> None:
        if self.row == 0:
            return
        self.writer.write_table(self.tablet)
        self.writer.flush()
        self.tablet = Tablet(self.field_cols, self.types, 2048)
        self.row = 0

    def close(self) -> None:
        self.flush()
        self.writer.close()
        if self.data_fh:
            self.data_fh.close()


def convert(bag_path: str, out_dir: str) -> Dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    with rosbag.Bag(bag_path, "r") as bag:
        info = bag.get_type_and_topic_info()
        topics = {t: d.msg_type for t, d in info.topics.items()}
        writers = {t: TopicWriter(out_dir, t, typ) for t, typ in topics.items()}
        bag_order = 0
        counts = {t: 0 for t in topics}
        for topic, msg, _t in bag.read_messages():
            typ = topics[topic]
            raw = serialize_message(msg)
            if typ == "sensor_msgs/PointCloud2":
                src_ns = stamp_ns(msg.header)
            elif typ == "rosgraph_msgs/Clock":
                src_ns = clock_ns(msg)
            elif typ == "tf2_msgs/TFMessage":
                src_ns = stamp_ns(msg.transforms[0].header) if msg.transforms else 0
            else:
                src_ns = stamp_ns(msg.header) if hasattr(msg, "header") else 0
            writers[topic].add(msg, raw, src_ns, bag_order)
            counts[topic] += 1
            bag_order += 1
        for w in writers.values():
            w.close()
    with open(bag_path, "rb") as bf:
        source_sha = hashlib.sha256(bf.read()).hexdigest()
    manifest = {
        "source_bag": bag_path, "source_sha256": source_sha,
        "counts": counts, "total": sum(counts.values()),
        "same_ms_collisions": {t: count_same_ms(w.stamps) for t, w in writers.items()},
        "tsfile_time_semantics": "bag_order (unique); source_stamp_ns preserved",
        "topics": {t: {"msg_type": topics[t], "dir": os.path.join(out_dir, t.strip("/").replace("/", "_"))} for t in topics},
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bag", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    m = convert(a.bag, a.out)
    print(json.dumps(m, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


