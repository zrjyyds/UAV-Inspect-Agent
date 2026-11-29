#!/usr/bin/env python3
import json, os, sys
from tsfile import TsFileReader
out=sys.argv[1]; table="iris_0_velodyne_points"
ts=os.path.join(out, table, "data.tsfile")
r=TsFileReader(ts); sch=r.get_table_schema(table)
cols=[c.column_name for c in sch.get_columns()]
rep={"columns":len(cols)}
rs=r.query_table_by_row(table, cols, 0, 5)
rows=[]
while rs.next():
    rows.append({"time":rs.get_value_by_name("time"),"width":rs.get_value_by_name("width"),
                 "sha16":str(rs.get_value_by_name("data_sha256"))[:16]})
rep["first5"]=rows
rs2=r.query_table_by_row(table, cols, 405, 20)
n=0
while rs2.next(): n+=1
rep["tail_405_20_rows"]=n
r.close()
print(json.dumps(rep, indent=1))
json.dump(rep, open(os.path.join(out,"query_report.json"),"w"), indent=1)
