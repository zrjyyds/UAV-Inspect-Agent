"""P2 query / reconstruction CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

from .query import IntegrityError, QueryError, TopicNotFound, TsFileQuery
from .reconstruct import message_bytes, pointcloud_msg


def _summary(row):
    return {k: row[k] for k in (
        "bag_order", "source_stamp_ns", "msg_type", "header_frame_id",
        "header_stamp_secs", "header_stamp_nsecs", "fields", "width", "height",
        "point_step", "row_step", "is_bigendian", "is_dense", "data_stored_size",
        "data_original_size", "data_sha256", "raw_len", "raw_sha256",
    ) if k in row}


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--out", required=True)

    q = sub.add_parser("query")
    q.add_argument("--out", required=True)
    q.add_argument("--topic", required=True)
    q.add_argument("--start-ns", type=int)
    q.add_argument("--end-ns", type=int)
    q.add_argument("--offset", type=int, default=0)
    q.add_argument("--limit", type=int, default=20)
    q.add_argument("--json", action="store_true")

    r = sub.add_parser("reconstruct")
    r.add_argument("--out", required=True)
    r.add_argument("--topic", required=True)
    r.add_argument("--start-ns", type=int)
    r.add_argument("--end-ns", type=int)
    r.add_argument("--offset", type=int, default=0)
    r.add_argument("--limit", type=int, default=1)
    r.add_argument("--out-bytes", default="")
    args = ap.parse_args()
    try:
        client = TsFileQuery(args.out)
        if args.cmd == "list":
            print(json.dumps(client.topic_info(), indent=2))
            return 0
        rows = client.query(args.topic, args.start_ns, args.end_ns, args.limit, args.offset)
        if not rows:
            print(json.dumps({"status": "EMPTY", "topic": args.topic, "count": 0}))
            return 0
        if args.cmd == "query":
            print(json.dumps({"status": "OK", "topic": args.topic,
                              "count": len(rows), "rows": [_summary(x) for x in rows]}, indent=2))
            return 0
        # reconstruct
        row = rows[0]
        if row["msg_type"] == "sensor_msgs/PointCloud2":
            frame = client.pointcloud(args.topic, row)
            msg = pointcloud_msg(frame)
            raw = message_bytes(msg)
            data = frame.data
            extra = {
                "frame_id": frame.frame_id, "header_seq": frame.header_seq,
                "header_stamp_secs": frame.header_stamp_secs,
                "header_stamp_nsecs": frame.header_stamp_nsecs,
                "data_bytes": len(data), "data_sha256": frame.data_sha256,
                "fields_count": len(frame.fields),
                "fields": frame.fields,
                "raw_message_bytes": len(raw), "raw_message_sha256": hashlib.sha256(raw).hexdigest(),
            }
        else:
            msg, raw = client.message(args.topic, row)
            data = raw
            extra = {"raw_message_bytes": len(raw), "raw_message_sha256": hashlib.sha256(raw).hexdigest()}
        out_bytes = args.out_bytes
        if out_bytes:
            with open(out_bytes, "wb") as f:
                f.write(data)
        print(json.dumps({
            "status": "OK", "topic": args.topic, "msg_type": row["msg_type"],
            "bag_order": int(row["bag_order"]), "source_stamp_ns": int(row["source_stamp_ns"]),
            "payload_bytes": len(data), "payload_sha256": hashlib.sha256(data).hexdigest(),
            "payload_file": out_bytes, **extra,
        }, indent=2))
        return 0
    except TopicNotFound as exc:
        print(json.dumps({"status": "TOPIC_NOT_FOUND", "error": str(exc)}))
        return 2
    except IntegrityError as exc:
        print(json.dumps({"status": "INTEGRITY_FAIL", "error": str(exc)}))
        return 3
    except (QueryError, OSError) as exc:
        print(json.dumps({"status": "QUERY_FAIL", "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
