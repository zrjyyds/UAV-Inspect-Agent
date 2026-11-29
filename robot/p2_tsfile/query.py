"""Product query/reconstruction API over the existing P2 TsFile output.

This module reads only the existing on-disk TsFile/schema/manifest/payload.
It never reads the source bag.  The source bag is used only by the test oracle.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

import roslib.message
from tsfile import TsFileReader


class QueryError(RuntimeError):
    pass


class TopicNotFound(QueryError):
    pass


class IntegrityError(QueryError):
    pass


@dataclass(frozen=True)
class PointCloudFrame:
    topic: str
    bag_order: int
    source_stamp_ns: int
    header_seq: int
    frame_id: str
    header_stamp_secs: int
    header_stamp_nsecs: int
    fields: List[Dict[str, Any]]
    width: int
    height: int
    point_step: int
    row_step: int
    is_bigendian: bool
    is_dense: bool
    data_bytes: int
    data_sha256: str
    data: bytes


class TsFileQuery:
    def __init__(self, out_dir: str) -> None:
        self.out_dir = os.path.abspath(out_dir)
        manifest_path = os.path.join(self.out_dir, "manifest.json")
        if not os.path.exists(manifest_path):
            raise QueryError(f"manifest missing: {manifest_path}")
        with open(manifest_path) as f:
            self.manifest = json.load(f)
        self.topics = self.manifest["topics"]
        self._cache: Dict[str, List[Dict[str, Any]]] = {}

    def topic_info(self) -> List[Dict[str, Any]]:
        info = []
        for topic, meta in sorted(self.topics.items()):
            rows = self._rows(topic)
            stamps = [int(r["source_stamp_ns"]) for r in rows]
            info.append({
                "topic": topic, "msg_type": meta["msg_type"],
                "source_count": len(rows),
                "min_source_stamp_ns": min(stamps) if stamps else None,
                "max_source_stamp_ns": max(stamps) if stamps else None,
                "bag_order_min": min((int(r["bag_order"]) for r in rows), default=None),
                "bag_order_max": max((int(r["bag_order"]) for r in rows), default=None),
            })
        return info

    def _topic_dir(self, topic: str) -> str:
        if topic not in self.topics:
            raise TopicNotFound(topic)
        return os.path.join(self.out_dir, topic.strip("/").replace("/", "_"))

    def _rows(self, topic: str) -> List[Dict[str, Any]]:
        if topic in self._cache:
            return self._cache[topic]
        tdir = self._topic_dir(topic)
        schema_path = os.path.join(tdir, "schema.json")
        ts_path = os.path.join(tdir, "data.tsfile")
        if not os.path.exists(schema_path) or not os.path.exists(ts_path):
            raise QueryError(f"missing topic storage: {tdir}")
        with open(schema_path) as f:
            schema = json.load(f)
        cols = [c["name"] for c in schema["columns"] if c["category"] != "TIME"]
        reader = TsFileReader(ts_path)
        try:
            df = reader.query_table(schema["table_name"], cols).read_data_frame()
        finally:
            reader.close()
        rows = []
        for rec in df.to_dict("records"):
            rows.append({k: (v.item() if hasattr(v, "item") else v) for k, v in rec.items()})
        rows.sort(key=lambda r: int(r["bag_order"]))
        self._cache[topic] = rows
        return rows

    def query(self, topic: str, start_ns: Optional[int] = None, end_ns: Optional[int] = None,
              limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
        rows = self._rows(topic)
        if start_ns is not None:
            rows = [r for r in rows if int(r["source_stamp_ns"]) >= int(start_ns)]
        if end_ns is not None:
            rows = [r for r in rows if int(r["source_stamp_ns"]) < int(end_ns)]
        if offset:
            rows = rows[offset:]
        if limit is not None:
            rows = rows[:limit]
        return rows

    def _read_blob(self, tdir: str, row: Dict[str, Any]) -> bytes:
        path = os.path.join(tdir, str(row["data_file"]))
        if not os.path.exists(path):
            raise IntegrityError(f"payload missing: {path}")
        with open(path, "rb") as f:
            f.seek(int(row["data_offset"]))
            stored = f.read(int(row["data_stored_size"]))
        try:
            data = gzip.decompress(stored)
        except Exception as exc:
            raise IntegrityError(f"gzip corrupt: {exc}") from exc
        if len(data) != int(row["data_original_size"]):
            raise IntegrityError("data length mismatch")
        if hashlib.sha256(data).hexdigest() != row["data_sha256"]:
            raise IntegrityError("data sha256 mismatch")
        return data

    def pointcloud(self, topic: str, row: Dict[str, Any]) -> PointCloudFrame:
        tdir = self._topic_dir(topic)
        data = self._read_blob(tdir, row)
        fields = json.loads(row["fields"])
        return PointCloudFrame(
            topic=topic, bag_order=int(row["bag_order"]),
            source_stamp_ns=int(row["source_stamp_ns"]),
            header_seq=int(row["header_seq"]),
            frame_id=str(row["header_frame_id"]),
            header_stamp_secs=int(row["header_stamp_secs"]),
            header_stamp_nsecs=int(row["header_stamp_nsecs"]),
            fields=fields, width=int(row["width"]), height=int(row["height"]),
            point_step=int(row["point_step"]), row_step=int(row["row_step"]),
            is_bigendian=bool(row["is_bigendian"]), is_dense=bool(row["is_dense"]),
            data_bytes=len(data), data_sha256=hashlib.sha256(data).hexdigest(), data=data,
        )

    def generic_raw(self, topic: str, row: Dict[str, Any]) -> bytes:
        raw = base64.b64decode(str(row["raw_msg_b64"]).encode("ascii"))
        if len(raw) != int(row["raw_len"]):
            raise IntegrityError("raw length mismatch")
        if hashlib.sha256(raw).hexdigest() != row["raw_sha256"]:
            raise IntegrityError("raw sha256 mismatch")
        return raw

    def message(self, topic: str, row: Dict[str, Any]):
        raw = self.generic_raw(topic, row)
        cls = roslib.message.get_message_class(str(row["msg_type"]))
        if cls is None:
            raise QueryError(f"message class unavailable: {row['msg_type']}")
        msg = cls()
        msg.deserialize(raw)
        return msg, raw

    def get_pointcloud_frames(self, topic: str, start_ns: Optional[int] = None,
                              end_ns: Optional[int] = None, limit: Optional[int] = None,
                              offset: int = 0) -> List[PointCloudFrame]:
        rows = self.query(topic, start_ns, end_ns, limit, offset)
        return [self.pointcloud(topic, r) for r in rows]

    def get_odometry(self, topic: str, **kw):
        rows = self.query(topic, **kw)
        return [self.message(topic, r) for r in rows]

    def get_tf(self, topic: str, **kw):
        rows = self.query(topic, **kw)
        return [self.message(topic, r) for r in rows]

    def get_clock(self, topic: str, **kw):
        rows = self.query(topic, **kw)
        return [self.message(topic, r) for r in rows]
