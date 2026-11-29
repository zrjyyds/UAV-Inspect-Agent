#!/usr/bin/env python3
"""Readback + integrity verification of the generated TsFile (python3.10)."""
import hashlib, json, os, sys
from tsfile import TsFileReader

def main():
    out_dir = sys.argv[1]
    table_name = sys.argv[2]
    ts = os.path.join(out_dir, table_name, "data.tsfile")
    frames = [json.loads(l) for l in open(os.path.join(out_dir, "stage1", "frames.jsonl"))]
    blob = open(os.path.join(out_dir, "stage1", "data.bin"), "rb").read()

    r = TsFileReader(ts)
    sch = r.get_table_schema(table_name)
    cols = [c.column_name for c in sch.get_columns()]
    rs = r.query_table_by_row(table_name, cols, 0, 100000)
    rows = []
    while rs.next():
        rows.append({c: rs.get_value_by_name(c) for c in cols})
    r.close()

    ok_meta = ok_data = 0
    for i, f in enumerate(frames[:len(rows)]):
        row = rows[i]
        if int(row["width"]) == int(f["width"]) and int(row["point_step"]) == int(f["point_step"]) \
           and int(row["source_stamp_ns"]) == int(f["source_stamp_ns"]):
            ok_meta += 1
        off = int(row["data_offset"]); sz = int(row["data_stored_size"])
        chunk = blob[off:off+sz]
        if hashlib.sha256(chunk).hexdigest() == row["data_sha256"] == f["data_sha256"]:
            ok_data += 1

    rep = {"tsfile": ts, "table": table_name, "columns": len(cols),
           "rows_in_tsfile": len(rows), "rows_in_stage1": len(frames),
           "meta_match": ok_meta, "data_sha256_match": ok_data,
           "integrity_ok": (len(rows) == len(frames)) and (ok_data == len(frames)),
           "sample": {k: rows[0][k] for k in ("time","source_stamp_ns","width","point_step","header_frame_id","data_sha256")} if rows else None}
    print(json.dumps(rep, indent=1))
    json.dump(rep, open(os.path.join(out_dir, "readback_report.json"), "w"), indent=1)

if __name__ == "__main__":
    main()
