"""Multi-waypoint task executor with task state, pause/abort and failure handling."""
import math


STATE_PENDING = "PENDING"
STATE_ACTIVE = "ACTIVE"
STATE_REACHED = "REACHED"
STATE_FAILED = "FAILED"
STATE_SKIPPED = "SKIPPED"


class WaypointTask:
    def __init__(self, waypoints, tol=0.15, per_wp_timeout_s=30.0, max_failures=2):
        self.waypoints = list(waypoints)
        self.tol = tol
        self.timeout = per_wp_timeout_s
        self.max_failures = max_failures
        self.states = [STATE_PENDING] * len(self.waypoints)
        self.index = 0
        self.paused = False
        self.aborted = False
        self.abort_reason = ""
        self.failures = 0
        self.log = []

    def _dist(self, fb, wp):
        return math.sqrt((fb["x"] - wp["x"]) ** 2 + (fb["y"] - wp["y"]) ** 2)

    def run(self, motion, clock, dt=0.1, max_steps=100000):
        """Execute all waypoints. clock is a callable returning simulated seconds."""
        motion.connect()
        total = 0
        while self.index < len(self.waypoints) and not self.aborted:
            if self.paused:
                clock.advance(dt)
                total += 1
                if total > max_steps:
                    self.abort("paused too long")
                    break
                continue
            wp = self.waypoints[self.index]
            if self.states[self.index] == STATE_PENDING:
                motion.command(wp)
                self.states[self.index] = STATE_ACTIVE
                start = clock.now()
                self.log.append(("command", self.index, wp))
            step_budget = 0
            while self.states[self.index] == STATE_ACTIVE and not self.aborted:
                if hasattr(motion, "step"):
                    motion.step(dt)
                fb = motion.feedback()
                if self._dist(fb, wp) <= self.tol:
                    self.states[self.index] = STATE_REACHED
                    self.log.append(("reached", self.index, fb))
                    break
                if clock.now() - start > self.timeout:
                    self.states[self.index] = STATE_FAILED
                    self.failures += 1
                    self.log.append(("timeout", self.index, fb))
                    break
                clock.advance(dt)
                step_budget += 1
                if step_budget > max_steps:
                    self.states[self.index] = STATE_FAILED
                    self.failures += 1
                    break
            if self.states[self.index] == STATE_FAILED:
                if self.failures > self.max_failures:
                    self.abort("too many failures")
                    break
                # skip and continue: failure is recorded, task continues
                self.states[self.index] = STATE_SKIPPED
            self.index += 1
        return self.result()

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def abort(self, reason):
        self.aborted = True
        self.abort_reason = reason

    def result(self):
        return {
            "total": len(self.waypoints),
            "reached": self.states.count(STATE_REACHED),
            "failed": self.states.count(STATE_FAILED),
            "skipped": self.states.count(STATE_SKIPPED),
            "pending": self.states.count(STATE_PENDING),
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "states": list(self.states),
            "log": self.log,
        }


class SimClock:
    """Monotonic simulated clock."""

    def __init__(self, t0=0.0):
        self.t = t0

    def now(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class DualClock:
    """Dual clock contract: sim time for motion, monotonic wall for liveness."""

    def __init__(self, sim_now=None, wall_now=None):
        import time
        self._sim = sim_now or (lambda: 0.0)
        self._wall = wall_now or time.monotonic
        self._t0 = self._wall()
        self._last_sim = None
        self.sim_stalled = False
        self.sim_backwards = False
        self.low_rtf = False

    def sim(self):
        v = self._sim()
        if self._last_sim is not None:
            if v < self._last_sim:
                self.sim_backwards = True
            if abs(v - self._last_sim) < 1e-9:
                self.sim_stalled = True
        self._last_sim = v
        return v

    def wall(self):
        return self._wall()

    def elapsed_wall(self):
        return self._wall() - self._t0

    def rtf(self, window_s=1.0):
        a_sim = self.sim()
        a_wall = self.wall()
        import time as _t
        _t.sleep(window_s)
        b_sim = self.sim()
        b_wall = self.wall()
        dw = max(b_wall - a_wall, 1e-9)
        return (b_sim - a_sim) / dw

    def healthy(self, max_stall_s=5.0, min_rtf=0.05):
        return (not self.sim_stalled) and (not self.sim_backwards) and (self.elapsed_wall() < 1e9)
