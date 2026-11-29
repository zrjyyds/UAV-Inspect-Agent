#!/usr/bin/env python3
"""Stage 1 (python3.8 + rosbag): extract PointCloud2 frames from a ROS bag
into a neutral interchange set (frames.jsonl + data.bin).

Why split: on this host rosbag exists only for py3.8 while the tsfile package
requires py>=3.9. The two stages keep the exact same column contract as
p2_tsfile/common.pointcloud_schema, so stage 2 writes an identical TsFile.
"""
import base64
import hashlib
import json
import sys

import rosbag


def main():
    bag_path = sys.argv[1]
    topic = sys.argv[2]
    out_dir = sys.argv[3]
    limit = int(sys.argv[4]) if len(sys.argv) > 4 else 0

    import os
    os.makedirs(out_dir, exist_ok=True)
    data_path = os.path.join(out_dir, "data.bin")
    frames = []
    offset = 0
    with open(data_path, "wb") as fd, rosbag.Bag(bag_path) as bag:
        order = 0
        for _tn, msg, t in bag.read_messages(topics=[topic]):
            data = msg.data if isinstance(msg.data, bytes) else bytes(msg.data)
            h = hashlib.sha256(data).hexdigest()
            fd.write(data)
            frames.append({
                "bag_order": order,
                "source_stamp_ns": int(t.secs) * 1_000_000_000 + int(t.nsecs),
                "msg_type": "sensor_msgs/PointCloud2",
                "header_seq": int(msg.header.seq),
                "header_stamp_secs": int(msg.header.stamp.secs),
                "header_stamp_nsecs": int(msg.header.stamp.nsecs),
                "header_frame_id": str(msg.header.frame_id),
                "height": int(msg.height),
                "width": int(msg.width),
                "fields": json.dumps([{"name": f.name, "offset": int(f.offset),
                                       "datatype": int(f.datatype), "count": int(f.count)}
                                      for f in msg.fields],
                                     sort_keys=True, separators=(",", ":")),
                "is_bigendian": 1 if msg.is_bigendian else 0,
                "point_step": int(msg.point_step),
                "row_step": int(msg.row_step),
                "is_dense": 1 if msg.is_dense else 0,
                "data_file": "data.bin",
                "data_offset": offset,
                "data_stored_size": len(data),
                "data_original_size": len(data),
                "data_sha256": h,
            })
            offset += len(data)
            order += 1
            if limit and order >= limit:
                break

    with open(os.path.join(out_dir, "frames.jsonl"), "w") as f:
        for r in frames:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    meta = {"bag": bag_path, "topic": topic, "frames": len(frames),
            "data_bytes": offset,
            "data_sha256": hashlib.sha256(open(data_path, "rb").read()).hexdigest()}
    with open(os.path.join(out_dir, "stage1.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
