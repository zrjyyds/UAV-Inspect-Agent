"""ROS message reconstruction from the P2 TsFile contract."""
from __future__ import annotations

from typing import Any, Dict

import roslib.message
from sensor_msgs.msg import PointCloud2, PointField
from std_msgs.msg import Header

from .query import PointCloudFrame


def pointcloud_msg(frame: PointCloudFrame) -> PointCloud2:
    msg = PointCloud2()
    msg.header = Header()
    msg.header.seq = int(frame.header_seq)
    msg.header.stamp.secs = int(frame.header_stamp_secs)
    msg.header.stamp.nsecs = int(frame.header_stamp_nsecs)
    msg.header.frame_id = frame.frame_id
    msg.height = int(frame.height)
    msg.width = int(frame.width)
    msg.fields = [
        PointField(name=str(f["name"]), offset=int(f["offset"]),
                   datatype=int(f["datatype"]), count=int(f["count"]))
        for f in frame.fields
    ]
    msg.is_bigendian = bool(frame.is_bigendian)
    msg.point_step = int(frame.point_step)
    msg.row_step = int(frame.row_step)
    msg.is_dense = bool(frame.is_dense)
    msg.data = frame.data
    return msg


def generic_message(topic: str, row: Dict[str, Any], raw: bytes):
    cls = roslib.message.get_message_class(str(row["msg_type"]))
    if cls is None:
        raise ValueError(f"message class unavailable: {row['msg_type']}")
    msg = cls()
    msg.deserialize(raw)
    return msg


def message_bytes(msg) -> bytes:
    import io
    b = io.BytesIO()
    msg.serialize(b)
    return b.getvalue()
