#!/usr/bin/env python3
"""TsFile query + negative tests (python3.10)."""
import json
import os
import sys

from tsfile import TsFileReader


def main():
    out = sys.argv[1]
    table = "iris_0_velodyne_points"
    ts = os.path.join(out, table, "data.tsfile")
    rep = {}

    r = TsFileReader(ts)
    sch = r.get_table_schema(table)
    cols = [c.column_name for c in sch.get_columns()]
    rep["columns"] = len(cols)

    rs = r.query_table_by_row(table, cols, 0, 5)
    head = []
    while rs.next():
        head.append({"time": rs.get_value_by_name("time"),
                     "width": rs.get_value_by_name("width"),
                     "sha16": str(rs.get_value_by_name("data_sha256"))[:16]})
    rep["first_rows"] = head

    rs2 = r.query_table_by_row(table, cols, 400, 50)
    n = 0
    while rs2.next():
        n += 1
    rep["slice_400_50_rows"] = n

    rs3 = r.query_table_by_row(table, cols, 410, 10)
    n2 = 0
    while rs3.next():
        n2 += 1
    rep["tail_rows"] = n2
    r.close()

    # negative 1: truncated file
    tr = "/tmp/trunc.tsfile"
    with open(tr, "wb") as f:
        f.write(open(ts, "rb").read()[:200])
    try:
        x = TsFileReader(tr)
        x.get_table_schema(table)
        x.close()
        rep["neg_truncation"] = "NOT_DETECTED"
    except Exception as e:
        rep["neg_truncation"] = "detected: %s" % type(e).__name__

    # negative 2: missing table
    try:
        x = TsFileReader(ts)
        x.query_table_by_row("no_such_table", ["time"], 0, 1)
        x.close()
        rep["neg_missing_table"] = "NOT_DETECTED"
    except Exception as e:
        rep["neg_missing_table"] = "detected: %s" % type(e).__name__

    # negative 3: zero-length tsfile
    z = "/tmp/zero.tsfile"
    open(z, "wb").close()
    try:
        x = TsFileReader(z)
        x.get_table_schema(table)
        x.close()
        rep["neg_zero_length"] = "NOT_DETECTED"
    except Exception as e:
        rep["neg_zero_length"] = "detected: %s" % type(e).__name__

    # sidecar association
    blob = os.path.join(out, "stage1", "data.bin")
    rep["data_bin_bytes"] = os.path.getsize(blob)
    rep["tsfile_bytes"] = os.path.getsize(ts)
    print(json.dumps(rep, indent=1))
    json.dump(rep, open(os.path.join(out, "query_report.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
