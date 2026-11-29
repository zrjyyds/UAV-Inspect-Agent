"""ROS bag management + offline replay (topic extraction, time-indexed iteration)."""
import os


def bag_info(path):
    import rosbag
    b = rosbag.Bag(path)
    try:
        info = b.get_type_and_topic_info()
        out = {"path": path, "size": os.path.getsize(path), "duration": b.get_end_time() - b.get_start_time()}
        out["topics"] = {t: {"type": v.msg_type, "count": v.message_count,
                             "freq": round(v.frequency, 2) if v.frequency else None}
                         for t, v in info.topics.items()}
        return out
    finally:
        b.close()


def extract_poses(path, topic="/mavros/local_position/pose"):
    """Return [(t, x, y, z)] from a pose topic."""
    import rosbag
    out = []
    b = rosbag.Bag(path)
    try:
        for _, m, t in b.read_messages(topics=[topic]):
            p = m.pose.position
            out.append((t.to_sec(), p.x, p.y, p.z))
    finally:
        b.close()
    return out


def replay(path, topics, on_message, rate=1.0, max_messages=None):
    """Offline replay: call on_message(topic, msg, t) in bag order.

    rate=1.0 replays at original timing (no sleep by default in offline tests).
    """
    import rosbag
    n = 0
    b = rosbag.Bag(path)
    try:
        for topic, msg, t in b.read_messages(topics=topics):
            on_message(topic, msg, t)
            n += 1
            if max_messages and n >= max_messages:
                break
    finally:
        b.close()
    return n


class BagIndex:
    """Lightweight index so repeated offline queries do not re-read the bag."""

    def __init__(self, path):
        self.path = path
        self.info = None

    def build(self):
        self.info = bag_info(self.path)
        return self.info

    def has_topic(self, topic):
        return bool(self.info and topic in self.info.get("topics", {}))
