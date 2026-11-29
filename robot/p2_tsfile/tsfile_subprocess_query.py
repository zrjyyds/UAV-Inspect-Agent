#!/usr/bin/env python3
"""Query a TsFile inside an isolated child process.

Rationale: the native tsfile reader segfaults on malformed files and on some
offset queries (recorded in UAV-009). Running the query in a child process keeps
the caller alive and turns a crash into a captured exit code.

Application-level fallback: full-table read + filtering in Python.
"""
import json
import os
import subprocess
import sys
import tempfile

QUERY_WORKER = r'''
import json, sys
from tsfile import TsFileReader
path, table, offset, limit, cols_json = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
cols = json.loads(cols_json)
r = TsFileReader(path)
sch = r.get_table_schema(table)
all_cols = [c.column_name for c in sch.get_columns()]
sel = cols or all_cols
rs = r.query_table_by_row(table, sel, offset, limit)
rows = []
while rs.next():
    rows.append({c: rs.get_value_by_name(c) for c in sel})
r.close()
print(json.dumps({"ok": True, "rows": rows}, default=str))
'''


def _env():
    env = dict(os.environ)
    py = "/opt/conda/envs/tsfile_py310/bin/python"
    return env, py


def query_isolated(tsfile, table, offset=0, limit=10, columns=None, timeout=60):
    """Run the query in a child process. Returns dict with ok/rows/exit/timeout."""
    if not os.path.isfile(tsfile):
        return {"ok": False, "error": "file_missing", "exit": None, "timeout": False}
    if offset < 0 or limit < 0:
        return {"ok": False, "error": "invalid_params", "exit": None, "timeout": False}

    env, py = _env()
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(QUERY_WORKER)
        worker = f.name
    try:
        p = subprocess.run([py, worker, tsfile, table, str(offset), str(limit),
                            json.dumps(columns or [])],
                           capture_output=True, text=True, timeout=timeout, env=env)
        if p.returncode != 0:
            return {"ok": False, "error": "child_failed", "exit": p.returncode,
                    "stderr": (p.stderr or "")[-400:], "timeout": False}
        try:
            data = json.loads(p.stdout.strip().splitlines()[-1])
        except Exception:
            return {"ok": False, "error": "bad_output", "exit": 0, "timeout": False}
        data["exit"] = 0
        data["timeout"] = False
        return data
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout", "exit": None, "timeout": True}
    finally:
        try:
            os.unlink(worker)
        except OSError:
            pass


def query_full_then_filter(tsfile, table, predicate, limit=100000, timeout=120):
    """Application-level fallback: full-table read, filter in Python."""
    res = query_isolated(tsfile, table, 0, limit, None, timeout)
    if not res.get("ok"):
        return res
    rows = [r for r in res["rows"] if predicate(r)]
    return {"ok": True, "rows": rows, "fallback": "full_table_plus_filter",
            "scanned": len(res["rows"]), "matched": len(rows),
            "exit": 0, "timeout": False}


if __name__ == "__main__":
    ts = sys.argv[1]
    table = sys.argv[2]
    out = query_isolated(ts, table, 0, 3)
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
