#!/usr/bin/env python3
"""Project process lifecycle guard.

Every process this project starts must be REGISTERED here (pid + kernel start
time + cmdline + ROS master + workdir + task). Cleanup only kills registry
entries whose identity still verifies; anything unverified is refused.

Nothing in this module ever matches by process name, user, or "is root".

CLI:
  proc_guard.py register --name X --pid N --task T [--master URI] [--workdir D]
  proc_guard.py list
  proc_guard.py verify --name X
  proc_guard.py kill --name X [--dry-run]
  proc_guard.py reap --task T [--dry-run]
"""
import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time

ROOT = "/opt/uav-inspect-agent"
REGISTRY = os.path.join(ROOT, "outputs/proc_registry.json")


# --------------------------------------------------------------------------- kernel facts
def is_alive(pid):
    """True only for a live (non-zombie) process."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            data = f.read()
        state = data[data.rfind(")") + 2:].split()[0]
        return state not in ("Z", "X", "x")
    except Exception:
        return False


def proc_starttime(pid):
    """Kernel start time of a PID (clock ticks since boot); None if absent."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            data = f.read()
        # comm may contain spaces/parens -> split after the last ')'
        rest = data[data.rfind(")") + 2:].split()
        return int(rest[19])          # field 22 overall
    except Exception:
        return None


def proc_cmdline(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", "ignore").strip()
    except Exception:
        return None


def proc_environ(pid, key):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            for kv in f.read().split(b"\0"):
                if kv.startswith(key.encode() + b"="):
                    return kv.split(b"=", 1)[1].decode("utf-8", "ignore")
    except Exception:
        return None
    return None


def proc_cwd(pid):
    try:
        return os.readlink("/proc/%d/cwd" % pid)
    except Exception:
        return None


# --------------------------------------------------------------------------- registry
def _load():
    try:
        with open(REGISTRY) as f:
            return json.load(f)
    except Exception:
        return {"entries": []}


def _save(reg):
    os.makedirs(os.path.dirname(REGISTRY), exist_ok=True)
    tmp = REGISTRY + ".tmp"
    with open(tmp, "w") as f:
        json.dump(reg, f, indent=1)
    os.replace(tmp, REGISTRY)


def register(name, pid, task, master=None, workdir=None, note=""):
    pid = int(pid)
    st = proc_starttime(pid)
    cmd = proc_cmdline(pid)
    if st is None or cmd is None:
        return None, "process_not_found"
    entry = {"name": name, "pid": pid, "starttime": st,
             "cmdline_sha": hashlib.sha256(cmd.encode()).hexdigest()[:16],
             "cmdline": cmd[:300], "task": task,
             "master": master or proc_environ(pid, "ROS_MASTER_URI") or "",
             "workdir": workdir or proc_cwd(pid) or "",
             "registered_at": time.time(), "note": note}
    reg = _load()
    reg["entries"] = [e for e in reg["entries"] if not (e["name"] == name and e["pid"] == pid)]
    reg["entries"].append(entry)
    _save(reg)
    return entry, ""


def verify(entry):
    """Return (ok, reason). Rejects PID reuse, vanished processes and cmdline drift."""
    pid = entry.get("pid")
    if not pid or not is_alive(pid):
        return False, "process_gone"
    st = proc_starttime(pid)
    if st is None:
        return False, "starttime_unreadable"
    if st != entry.get("starttime"):
        return False, "pid_reused"            # different process now owns this pid
    cmd = proc_cmdline(pid) or ""
    if hashlib.sha256(cmd.encode()).hexdigest()[:16] != entry.get("cmdline_sha"):
        return False, "cmdline_mismatch"
    return True, "verified"


def kill(name=None, task=None, dry_run=False, grace=8):
    reg = _load()
    out = []
    for e in list(reg["entries"]):
        if name and e["name"] != name:
            continue
        if task and e.get("task") != task:
            continue
        ok, why = verify(e)
        if not ok:
            out.append({"name": e["name"], "pid": e["pid"], "action": "refused", "reason": why})
            if why == "process_gone":
                reg["entries"].remove(e)
            continue
        if dry_run:
            out.append({"name": e["name"], "pid": e["pid"], "action": "would_kill", "reason": why})
            continue
        try:
            os.kill(e["pid"], signal.SIGTERM)
        except ProcessLookupError:
            out.append({"name": e["name"], "pid": e["pid"], "action": "gone"})
            reg["entries"].remove(e)
            continue
        t0 = time.time()
        while time.time() - t0 < grace and is_alive(e["pid"]):
            time.sleep(0.2)
        if is_alive(e["pid"]):
            try:
                os.kill(e["pid"], signal.SIGKILL)
            except Exception:
                pass
        out.append({"name": e["name"], "pid": e["pid"], "action": "killed"})
        reg["entries"].remove(e)
    _save(reg)
    return out


def spawn(cmd, name, task, master=None, cwd=None, log=None):
    """Start a process in its own session and register it atomically."""
    logf = open(log, "a") if log else subprocess.DEVNULL
    p = subprocess.Popen(cmd, shell=isinstance(cmd, str), cwd=cwd or ROOT,
                         stdout=logf, stderr=subprocess.STDOUT,
                         start_new_session=True, close_fds=True)
    entry, err = register(name, p.pid, task, master=master, workdir=cwd or ROOT)
    return {"pid": p.pid, "entry": entry, "error": err}


def list_entries():
    reg = _load()
    rows = []
    for e in reg["entries"]:
        ok, why = verify(e)
        rows.append({**{k: e[k] for k in ("name", "pid", "task", "master", "cmdline")},
                     "alive": ok, "reason": why})
    return rows


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register")
    r.add_argument("--name", required=True); r.add_argument("--pid", type=int, required=True)
    r.add_argument("--task", required=True); r.add_argument("--master")
    r.add_argument("--workdir")
    v = sub.add_parser("verify"); v.add_argument("--name", required=True)
    k = sub.add_parser("kill"); k.add_argument("--name"); k.add_argument("--dry-run", action="store_true")
    rp = sub.add_parser("reap"); rp.add_argument("--task", required=True)
    rp.add_argument("--dry-run", action="store_true")
    sub.add_parser("list")
    a = ap.parse_args()

    if a.cmd == "register":
        e, err = register(a.name, a.pid, a.task, a.master, a.workdir)
        print(json.dumps({"entry": e, "error": err}, ensure_ascii=False))
    elif a.cmd == "list":
        print(json.dumps(list_entries(), indent=1, ensure_ascii=False))
    elif a.cmd == "verify":
        reg = _load()
        ent = next((x for x in reg["entries"] if x["name"] == a.name), None)
        print(json.dumps({"found": bool(ent), "verify": verify(ent) if ent else None}, ensure_ascii=False))
    elif a.cmd in ("kill", "reap"):
        print(json.dumps(kill(a.name if a.cmd == "kill" else None,
                              a.task if a.cmd == "reap" else None,
                              a.dry_run), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
