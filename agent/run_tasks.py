"""Real/Simulated agent task evaluation runner."""
import json, sys, time, urllib.request

B = "http://127.0.0.1:18765"
TASKS = [("T1", "查找最近一次成功采集实验并查看Bag详情"),
         ("T2", "查询雷达TsFile数据并验证数据完整性"),
         ("T3", "读取累计SLAM地图并分析覆盖率"),
         ("T4", "查询语义预测结果并说明质量限制"),
         ("T5", "制定补充扫描计划并验证路径，然后离线模拟执行"),
         ("T6", "汇总已有工具证据生成巡检报告")]

def get(p): return json.loads(urllib.request.urlopen(B + p, timeout=60).read())
def post(p, b):
    r = urllib.request.Request(B + p, data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=300).read())

def run(mode="real", max_steps=10, budget=80000, out="config/real_T1_T6.json"):
    rows = []
    for name, task in TASKS:
        time.sleep(6)   # pacing: avoid provider-side rate limiting
        r = post("/api/agent/run", {"task": task, "mode": mode,
                                    "max_steps": max_steps, "token_budget": budget})
        tid = r["data"]["task_id"]
        for _ in range(200):
            time.sleep(2)
            d = get("/api/agent/status?task_id=" + tid)["data"]
            if d.get("state") in ("DONE", "DEGRADED", "FAILED"):
                break
        st = d.get("steps") or []
        rows.append({"task": name, "prompt": task, "verdict": d.get("verdict"),
                     "tools": [(s["tool"], s["status"]) for s in st],
                     "tokens": d.get("tokens"), "requests": d.get("model_requests"),
                     "elapsed": d.get("elapsed_s"), "evidence": len(d.get("evidence") or []),
                     "real": d.get("is_real_llm"),
                     "final": (d.get("final") or {}).get("type")})
        print(name, d.get("verdict"), "steps=", len(st), "tokens=", d.get("tokens"),
              [s["tool"] for s in st], flush=True)
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for x in rows if x["verdict"] in ("SUCCESS", "EXPECTED_GATE"))
    print("ACCEPT %d/%d tokens=%d requests=%d" % (
        ok, len(rows), sum(x["tokens"] or 0 for x in rows),
        sum(x["requests"] or 0 for x in rows)))
    return rows

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "real"
    run(mode=mode)
