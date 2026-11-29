"""Local unified entry: Agent APIs + reverse proxy to the remote workbench.

Listens on 127.0.0.1:18765 (Owner's existing URL).
  /agent, /api/agent/*        -> handled locally (Agent decisions)
  everything else             -> proxied to the remote web bench via SSH tunnel
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import agent_core     # noqa: E402
import config_store   # noqa: E402
from remote_client import RemoteToolClient, RemoteUnavailable  # noqa: E402

PORT = int(os.environ.get("LOCAL_AGENT_PORT", "18765"))
WEB_DIR = os.path.join(HERE, "web")
TASKS = {}
RUNTIMES = {}
_LOCK = threading.Lock()


def _client():
    cfg = config_store.load()
    token = os.environ.get("ROBOT_TOOL_TOKEN", "")
    if not token:
        tf = os.path.join(HERE, "config", "robot_tool_token.txt")
        if os.path.exists(tf):
            with open(tf) as f:
                token = f.read().strip()
    return RemoteToolClient(cfg.get("remote_tool_url"), token, timeout=int(cfg.get("timeout", 120)))


def _json(handler, obj, status=200):
    body = json.dumps(obj, ensure_ascii=False, default=str).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _file(handler, path, ctype="text/html; charset=utf-8"):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return _json(handler, {"ok": False, "error": "not_found"}, 404)
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---------------------------------------------------------------- proxy
    def _proxy(self, method):
        cfg = config_store.load()
        upstream = cfg.get("remote_web_url", "http://127.0.0.1:18767").rstrip("/")
        url = upstream + self.path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        req = urllib.request.Request(url, data=body, method=method,
                                     headers={"Content-Type": self.headers.get("Content-Type", "application/json")})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
                self.send_response(r.status)
                for k, v in r.headers.items():
                    if k.lower() in ("content-type", "content-length", "cache-control"):
                        continue
                    self.send_header(k, v)
                self.send_header("Content-Type", r.headers.get("Content-Type", "application/octet-stream"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except Exception as e:
            _json(self, {"ok": False, "error": "REMOTE_WEB_UNAVAILABLE", "detail": str(e)}, 502)

    # ---------------------------------------------------------------- GET
    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        q = parse_qs(u.query)
        if p in ("/", "/agent"):
            return _file(self, os.path.join(WEB_DIR, "agent.html"))
        if p == "/nav_common.js":
            return _file(self, os.path.join(WEB_DIR, "nav_common.js"), "application/javascript; charset=utf-8")
        if p == "/nav_common.css":
            return _file(self, os.path.join(WEB_DIR, "nav_common.css"), "text/css; charset=utf-8")
        if p == "/api/agent/config":
            return _json(self, {"ok": True, "data": config_store.sanitize(config_store.load()), "error": None})
        if p == "/api/agent/status":
            tid = (q.get("task_id") or [None])[0]
            if tid and tid in TASKS:
                return _json(self, {"ok": True, "data": TASKS[tid], "error": None})
            cl = _client()
            h = cl.health()
            return _json(self, {"ok": True, "data": {"remote": h, "tools": len(cl.schemas or [])}, "error": None})
        if p == "/api/agent/tools":
            try:
                cl = _client()
                return _json(self, {"ok": True, "data": {"tools": cl.sync_tools()}, "error": None})
            except RemoteUnavailable as e:
                return _json(self, {"ok": False, "error": "REMOTE_UNAVAILABLE", "detail": str(e)})
        if p == "/api/agent/history":
            items = [{"task_id": k, "task": v.get("task"), "state": v.get("state"),
                      "steps": len(v.get("steps") or []), "tokens": v.get("tokens")}
                     for k, v in list(TASKS.items())[-20:]]
            return _json(self, {"ok": True, "data": {"items": items}, "error": None})
        return self._proxy("GET")

    # ---------------------------------------------------------------- POST
    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}

        if p == "/api/agent/config":
            cfg = config_store.save(body)
            return _json(self, {"ok": True, "data": config_store.sanitize(cfg), "error": None})
        if p == "/api/agent/test_connection":
            return self._test_connection()
        if p == "/api/agent/run":
            return self._run(body)
        if p == "/api/agent/cancel":
            tid = body.get("task_id")
            rt = RUNTIMES.get(tid)
            if rt:
                rt.cancel()
                return _json(self, {"ok": True, "data": {"task_id": tid, "cancelled": True}})
            return _json(self, {"ok": False, "error": "task_not_found"})
        return self._proxy("POST")

    # ---------------------------------------------------------------- actions
    def _test_connection(self):
        cfg = config_store.load()
        cl = _client()
        h = cl.health()
        if not h.get("ok"):
            config_store.record_test(False)
            return _json(self, {"ok": False, "error": "REMOTE_UNAVAILABLE", "detail": h.get("error"),
                                "data": {"remote": False}})
        if not (cfg.get("base_url") and cfg.get("model") and cfg.get("api_key")):
            config_store.record_test(False)
            return _json(self, {"ok": False, "error": "model_not_configured",
                                "data": {"remote": True}})
        m = agent_core.DSMFlashModel(cfg["base_url"], cfg["model"], cfg["api_key"],
                                     timeout=int(cfg["timeout"]))
        t0 = time.time()
        try:
            out = m.generate([{"role": "user", "content": "ping"}], cl.openai_tools())
            fc = out.get("type") == "tool_call"
            config_store.record_test(True, fc)
            return _json(self, {"ok": True, "data": {"latency_s": round(time.time() - t0, 3),
                                                     "reply_type": out.get("type"),
                                                     "function_calling": fc,
                                                     "tokens": m.tokens, "remote": True}, "error": None})
        except Exception as e:
            config_store.record_test(False)
            return _json(self, {"ok": False, "error": "%s: %s" % (type(e).__name__, e),
                                "data": {"latency_s": round(time.time() - t0, 3)}})

    def _run(self, body):
        cfg = config_store.load()
        task = (body.get("task") or "").strip()
        if not task:
            return _json(self, {"ok": False, "error": "empty_task"})
        cl = _client()
        try:
            cl.sync_tools()
        except RemoteUnavailable as e:
            return _json(self, {"ok": False, "error": "REMOTE_UNAVAILABLE", "detail": str(e)})
        # NO silent fallback: real mode without credentials must be rejected explicitly.
        want_real = bool(body.get("use_real"))
        mode = body.get("mode") or ("real" if want_real else "sim")
        if mode == "real":
            missing = [k for k in ("base_url", "model", "api_key") if not cfg.get(k)]
            if missing:
                return _json(self, {"ok": False, "error": "REAL_MODE_UNCONFIGURED",
                                    "detail": "缺少配置: " + ", ".join(missing),
                                    "hint": "在「模型配置」中填写并保存后重试；或显式选择模拟模型"},
                             400)
            model = agent_core.DSMFlashModel(cfg["base_url"], cfg["model"], cfg["api_key"],
                                             timeout=int(cfg["timeout"]))
        elif mode == "sim":
            model = agent_core.SimulatedModel()
        else:
            return _json(self, {"ok": False, "error": "invalid_mode"}, 400)
        tid = "task-" + uuid.uuid4().hex[:8]
        mode = body.get("mode_name") or "analysis"
        env_ctx = {}
        try:
            r = cl.call("query_env_state", {})
            if r.get("ok"):
                env_ctx = r.get("data") or {}
        except Exception:
            pass
        rt = agent_core.AgentRuntime(model, cl,
                                     max_steps=int(body.get("max_steps", cfg.get("max_steps", 8))),
                                     token_budget=int(body.get("token_budget", cfg.get("token_budget", 40000))),
                                     mode=mode, env_context=env_ctx)
        with _LOCK:
            TASKS[tid] = {"task_id": tid, "task": task, "state": "RUNNING", "steps": [],
                          "model": model.name, "is_real_llm": model.is_real_llm,
                          "elapsed_s": 0, "tokens": 0, "final": None}
            RUNTIMES[tid] = rt

        def work():
            res = rt.run(task, {"defaults": body.get("defaults") or {}})
            res["task_id"] = tid
            res["state"] = "DONE" if res.get("final", {}).get("type") == "final" else "DEGRADED"
            # deterministic closeout: evidence + report are produced outside the LLM budget
            res["deterministic_report"] = _deterministic_report(res)
            TASKS[tid] = res

        threading.Thread(target=work, daemon=True).start()
        return _json(self, {"ok": True, "data": {"task_id": tid, "state": "RUNNING"}})


def _deterministic_report(res):
    """Build the task report from the trace alone (no model call, no budget)."""
    steps = res.get("steps") or []
    ok = [s for s in steps if s.get("status") == "OK"]
    flights = [s for s in steps if s.get("tool") == "execute_local_patrol" and s.get("status") == "OK"]
    maps = [s for s in steps if s.get("tool") == "snapshot_live_map" and s.get("status") == "OK"]
    envs = [s for s in steps if s.get("tool") == "query_env_state" and s.get("status") == "OK"]
    covs = [((e.get("data") or {}).get("coverage") or {}).get("ratio") for e in envs]
    return {
        "source": "deterministic closeout (no LLM call)",
        "task": res.get("task"), "model": res.get("model"), "is_real_llm": res.get("is_real_llm"),
        "verdict": res.get("verdict"),
        "steps": len(steps), "ok_steps": len(ok),
        "flights_ok": len(flights), "live_map_snapshots": len(maps),
        "map_versions": [(m.get("data") or {}).get("map_version") for m in maps],
        "coverage_series": [c for c in covs if c is not None],
        "evidence": [{"tool": e.get("tool"), "source": e.get("source")} for e in res.get("evidence") or []],
        "tokens": res.get("tokens"), "elapsed_s": res.get("elapsed_s"),
    }


def main():
    print("local agent server: http://127.0.0.1:%d  (agent=%s)" % (PORT, os.path.join(WEB_DIR, "agent.html")))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
