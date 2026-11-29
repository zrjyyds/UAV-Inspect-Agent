"""P2 exact ROS1 -> TsFile contracts.

TsFile time is an ingestion-order key (bag_order), not the ROS sim clock.
The original sim stamp is preserved in source_stamp_ns.  This avoids silent
collisions and keeps a unique TsFile row key.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
from typing import Any, Dict, List

from tsfile import ColumnCategory, ColumnSchema, TSDataType, TableSchema


def clean_name(topic: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", topic.strip("/"))


def stamp_ns(header) -> int:
    return int(header.stamp.secs) * 1_000_000_000 + int(header.stamp.nsecs)


def clock_ns(msg) -> int:
    return int(msg.clock.secs) * 1_000_000_000 + int(msg.clock.nsecs)


def serialize_message(msg) -> bytes:
    buf = io.BytesIO()
    msg.serialize(buf)
    return buf.getvalue()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fields_json(msg) -> str:
    return json.dumps([
        {"name": f.name, "offset": int(f.offset), "datatype": int(f.datatype), "count": int(f.count)}
        for f in msg.fields
    ], sort_keys=True, separators=(",", ":"))


def pointcloud_meta(msg) -> Dict[str, Any]:
    return {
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


COMMON_FIELDS = [
    ColumnSchema("source_stamp_ns", TSDataType.INT64, ColumnCategory.FIELD),
    ColumnSchema("bag_order", TSDataType.INT64, ColumnCategory.FIELD),
    ColumnSchema("msg_type", TSDataType.STRING, ColumnCategory.FIELD),
]


def pointcloud_schema(topic: str) -> TableSchema:
    fields = [
        ColumnSchema("time", TSDataType.TIMESTAMP, ColumnCategory.TIME),
        *COMMON_FIELDS,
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


def generic_schema(topic: str) -> TableSchema:
    fields = [
        ColumnSchema("time", TSDataType.TIMESTAMP, ColumnCategory.TIME),
        *COMMON_FIELDS,
        ColumnSchema("raw_len", TSDataType.INT64, ColumnCategory.FIELD),
        ColumnSchema("raw_sha256", TSDataType.STRING, ColumnCategory.FIELD),
        ColumnSchema("raw_msg_b64", TSDataType.STRING, ColumnCategory.FIELD),
    ]
    return TableSchema(clean_name(topic), fields)


def schema_json(schema: TableSchema) -> Dict[str, Any]:
    return {
        "table_name": schema.get_table_name(),
        "time_semantics": "ingestion_order_key; original stamp in source_stamp_ns",
        "columns": [
            {"name": c.column_name, "data_type": c.data_type.name, "category": c.category.name}
            for c in schema.get_columns()
        ],
    }


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def count_same_ms(stamps_ns: List[int]) -> int:
    seen = set()
    collisions = 0
    for ns in stamps_ns:
        ms = ns // 1_000_000
        if ms in seen:
            collisions += 1
        seen.add(ms)
    return collisions
