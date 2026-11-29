"""Physical-state verification + failure recovery classification (pure, unit-testable)."""


# ---------------- classification ----------------
def classify_state(z_rel, landed_flag, armed, max_ground=0.15, max_air=0.25):
    """Return 'landed' | 'airborne' | 'unknown' from physical feedback."""
    if not armed and landed_flag:
        return "landed"
    if z_rel is None:
        return "unknown"
    if z_rel <= max_ground and landed_flag:
        return "landed"
    if z_rel >= max_air and not landed_flag:
        return "airborne"
    return "unknown"


def recovery_action(state):
    """Map classified state to a safe disposition."""
    return {"landed": "disarm", "airborne": "land_then_disarm", "unknown": "land_then_disarm"}[state]


def recovery_ok(armed, landed_flag, z_rel, max_ground=0.15):
    """A cycle may only proceed when grounded and disarmed."""
    if armed:
        return False
    if z_rel is None:
        return False
    return z_rel <= max_ground and landed_flag


# ---------------- stage verification ----------------
def takeoff_ok(z_rel, armed, mode, min_height=0.35):
    return bool(armed) and mode == "OFFBOARD" and (z_rel is not None) and z_rel >= min_height


def hover_ok(samples, min_height=0.35, max_speed=0.35, min_duration_s=3.0):
    """samples: list of (t, z_rel, speed). Needs sustained height+low speed."""
    if not samples or len(samples) < 10:
        return False
    zs = [s[1] for s in samples]
    if min(zs) < min_height:
        return False
    sp = [s[2] for s in samples]
    if sp and (sum(sp) / len(sp)) > max_speed:
        return False
    return (samples[-1][0] - samples[0][0]) >= min_duration_s


def waypoint_ok(x, y, z_rel, tx, ty, tol=0.15, min_height=0.35):
    if x is None or y is None or z_rel is None:
        return False
    return abs(x - tx) <= tol and abs(y - ty) <= tol and z_rel >= min_height


def landed_ok(z_rel, landed_flag, armed, z_tol=0.12):
    if z_rel is None:
        return False
    return (z_rel <= z_tol) and landed_flag and (not armed)


def disarmed_ok(armed):
    return not bool(armed)


def envelope_ok(x, y, z_rel, max_radius=0.50, max_height=1.00):
    if x is None or y is None or z_rel is None:
        return False
    return (x * x + y * y) ** 0.5 <= max_radius and 0.0 <= z_rel <= max_height
