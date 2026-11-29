"""Unified motion interface: simulated (offline) and real (ROS/MAVROS) adapters.

Both adapters expose the same contract so the waypoint executor and the
coverage pipeline can run identically offline and on-vehicle.
"""
import math
from abc import ABC, abstractmethod


class MotionInterface(ABC):
    """Contract: any motion backend used by the waypoint executor."""

    @abstractmethod
    def connect(self):
        ...

    @abstractmethod
    def command(self, wp):
        """Command one waypoint. wp = dict(x,y,z,yaw). Returns bool."""

    @abstractmethod
    def feedback(self):
        """Return dict: x,y,z,yaw, reached(bool), state(str)."""

    @abstractmethod
    def abort(self, reason):
        ...

    def close(self):
        pass


class SimMotionAdapter(MotionInterface):
    """Deterministic offline adapter: integrates a point mass in simulated time."""

    def __init__(self, start=(0.0, 0.0, 0.0, 0.0), speed=0.5, tol=0.10):
        self.px, self.py, self.pz, self.pyaw = start
        self.speed = speed
        self.tol = tol
        self.target = None
        self.state = "IDLE"
        self.connected = False

    def connect(self):
        self.connected = True
        self.state = "READY"

    def command(self, wp):
        if not self.connected:
            raise RuntimeError("not connected")
        self.target = (wp["x"], wp["y"], wp.get("z", self.pz), wp.get("yaw", self.pyaw))
        self.state = "ACTIVE"
        return True

    def _dist(self):
        tx, ty, tz, _ = self.target
        return math.sqrt((tx - self.px) ** 2 + (ty - self.py) ** 2 + (tz - self.pz) ** 2)

    def step(self, dt):
        """Advance simulated motion by dt seconds (deterministic)."""
        if self.target is None or self.state != "ACTIVE":
            return
        d = self._dist()
        if d <= self.tol:
            self.px, self.py, self.pz, self.pyaw = self.target
            self.state = "REACHED"
            return
        step = min(self.speed * dt, d)
        tx, ty, tz, tyaw = self.target
        f = step / d
        self.px += (tx - self.px) * f
        self.py += (ty - self.py) * f
        self.pz += (tz - self.pz) * f
        self.pyaw = tyaw

    def feedback(self):
        return {"x": self.px, "y": self.py, "z": self.pz, "yaw": self.pyaw,
                "reached": self.state == "REACHED", "state": self.state}

    def abort(self, reason):
        self.state = "ABORTED"
        self.target = None

    def close(self):
        self.connected = False


class RosMotionAdapter(MotionInterface):
    """Real adapter skeleton bound to MAVROS + C++ setpoint streamer.

    Imported lazily so offline use never requires rospy.
    """

    def __init__(self, service_wait_s=10.0):
        self._rospy = None
        self._tgt = None
        self._state = None
        self._pose = None
        self._wait = service_wait_s
        self._last = None

    def _ensure(self):
        if self._rospy is not None:
            return
        import rospy
        from mavros_msgs.msg import State
        from geometry_msgs.msg import PoseStamped
        from uav_setpoint_streamer.srv import SetTarget
        self._rospy = rospy
        rospy.init_node("d2_03_motion", anonymous=True)
        rospy.wait_for_service("/setpoint_streamer/target", timeout=self._wait)
        self._tgt = rospy.ServiceProxy("/setpoint_streamer/target", SetTarget)
        self._last = {"x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0}
        self._state = None
        self._pose = None
        rospy.Subscriber("/mavros/state", State, lambda m: setattr(self, "_state", m), queue_size=1)
        rospy.Subscriber("/mavros/local_position/pose", PoseStamped,
                         lambda m: setattr(self, "_pose", m.pose.position), queue_size=1)

    def connect(self):
        self._ensure()
        t0 = self._rospy.Time.now()
        while (self._rospy.Time.now() - t0).to_sec() < self._wait:
            if self._state is not None and self._state.connected:
                return True
            self._rospy.sleep(0.2)
        raise RuntimeError("FCU not connected")

    def command(self, wp):
        self._ensure()
        r = self._tgt(x=float(wp["x"]), y=float(wp["y"]), z=float(wp["z"]),
                      yaw=float(wp.get("yaw", 0.0)), enable=True)
        self._last = dict(wp)
        return bool(r.ok)

    def feedback(self):
        self._ensure()
        if self._pose is None:
            return {"x": None, "y": None, "z": None, "yaw": None,
                    "reached": False, "state": "NO_POSE"}
        p = self._pose
        d = math.sqrt((self._last["x"] - p.x) ** 2 + (self._last["y"] - p.y) ** 2)
        return {"x": p.x, "y": p.y, "z": p.z, "yaw": self._last.get("yaw", 0.0),
                "reached": d <= 0.15, "state": "ACTIVE"}

    def abort(self, reason):
        self._ensure()
        from std_srvs.srv import Empty
        try:
            self._rospy.ServiceProxy("/setpoint_streamer/stop", Empty)()
        except Exception:
            pass
