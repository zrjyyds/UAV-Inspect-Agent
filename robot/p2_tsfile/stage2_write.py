#!/usr/bin/env python3
"""Stage 2 (python3.10 + tsfile): write the neutral interchange set into TsFile
using the exact column contract of p2_tsfile.common.pointcloud_schema."""
import hashlib
import json
import os
import sys

from tsfile import (ColumnCategory, ColumnSchema, TSDataType, Tablet,
                    TableSchema, TsFileTableWriter)


def clean_name(topic):
    import re
    return re.sub(r"[^a-zA-Z0-9_]", "_", topic.strip("/"))


def pointcloud_schema(topic):
    fields = [
        ColumnSchema("time", TSDataType.TIMESTAMP, ColumnCategory.TIME),
        ColumnSchema("source_stamp_ns", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("bag_order", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("msg_type", TSDataType.STRING, ColumnCategory.FIELD),
        ColumnSchema("header_seq", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("header_stamp_secs", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("header_stamp_nsecs", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("header_frame_id", TSDataType.STRING, ColumnCategory.FIELD),
        ColumnSchema("height", TSDataType.INT32, ColumnCategory.FIELD),
        ColumnSchema("width", TSDataType.INT32, ColumnCategory.FIELD),
        ColumnSchema("fields", TSDataType.STRING, ColumnCategory.FIELD),
        ColumnSchema("is_bigendian", TSDataType.INT32, ColumnCategory.FIELD),
        ColumnSchema("point_step", TSDataType.INT32, ColumnCategory.FIELD),
        ColumnSchema("row_step", TSDataType.INT32, ColumnCategory.FIELD),
        ColumnSchema("is_dense", TSDataType.INT32, ColumnCategory.FIELD),
        ColumnSchema("data_file", TSDataType.STRING, ColumnCategory.FIELD),
        ColumnSchema("data_offset", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("data_stored_size", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("data_original_size", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("data_sha256", TSDataType.STRING, ColumnCategory.FIELD),
    ]
    return TableSchema(clean_name(topic), fields)


def main():
    src = sys.argv[1]
    topic = sys.argv[2]
    out_dir = sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)

    schema = pointcloud_schema(topic)
    tdir = os.path.join(out_dir, clean_name(topic))
    os.makedirs(tdir, exist_ok=True)
    with open(os.path.join(tdir, "schema.json"), "w") as f:
        json.dump({"table_name": schema.get_table_name(),
                   "time_semantics": "ingestion_order_key; original stamp in source_stamp_ns",
                   "columns": [{"name": c.column_name, "data_type": c.data_type.name,
                                "category": c.category.name} for c in schema.get_columns()]},
                  f, indent=2, sort_keys=True)

    ts_path = os.path.join(tdir, "data.tsfile")
    writer = TsFileTableWriter(ts_path, schema)
    cols = [c.column_name for c in schema.get_columns() if c.category.name == "FIELD"]
    types = [c.data_type for c in schema.get_columns() if c.category.name == "FIELD"]
    tablet = Tablet(cols, types, 2048)

    n = 0
    tablet_row = 0
    with open(os.path.join(src, "frames.jsonl")) as f:
        for line in f:
            r = json.loads(line)
            tablet.set_table_name(schema.get_table_name())
            row_in_tablet = tablet_row
            tablet.timestamp_list[row_in_tablet] = int(r["source_stamp_ns"])
            for ci, c in enumerate(cols):
                v = r[c]
                tablet.data_list[ci][row_in_tablet] = str(v) if types[ci] == TSDataType.STRING else int(v)
            tablet_row += 1
            n += 1
            if tablet_row % 2048 == 0:
                writer.write_table(tablet)
                tablet = Tablet(cols, types, 2048)
                tablet_row = 0
    if tablet_row % 2048 != 0:
        writer.write_table(tablet)
    writer.close()

    size = os.path.getsize(ts_path)
    h = hashlib.sha256(open(ts_path, "rb").read()).hexdigest()
    meta = {"tsfile": ts_path, "rows": n, "size": size, "sha256": h,
            "table": schema.get_table_name()}
    with open(os.path.join(out_dir, "stage2.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
