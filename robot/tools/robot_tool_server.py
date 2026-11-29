"""Remote Robot Tool Server (Linux side).

Serves the 18 robot/data tools over HTTP on loopback only, for consumption by a
local Agent through an SSH local-forward tunnel.

Security:
  * binds 127.0.0.1 only
  * per-project bearer token (file mode 0600, generated on first start)
  * explicit tool whitelist; unknown tools rejected
  * remote-side argument validation and safety gates (never trusts the caller)
  * no shell exec, no arbitrary path reads, no flight-control endpoints
"""
import json
import os
import secrets
import sys
import time

from aiohttp import web

ROOT = "/opt/uav-inspect-agent"
sys.path.insert(0, ROOT)

PORT = int(os.environ.get("ROBOT_TOOL_PORT", "18766"))
TOKEN_FILE = os.path.join(ROOT, "outputs/.robot_tool_token")
VERSION = "robot-tool-server/1.0"
MAX_BODY = 2 * 1024 * 1024

CALLS = []          # bounded ring of recent calls for observability
MAX_CALLS = 200


def load_token():
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE) as f:
            t = f.read().strip()
            if t:
                return t
    t = secrets.token_urlsafe(32)
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(t)
    os.chmod(TOKEN_FILE, 0o600)
    return t


TOKEN = load_token()


# ---------------------------------------------------------------- tool layer
def _import_tools():
    from d2_03.agent_harness import TOOLS
    return TOOLS


def _validate_args(name, args, spec):
    """Remote-side validation: type checks on the declared schema.
    Returns (error, details) so callers can send structured recovery hints."""
    if not isinstance(args, dict):
        return "args_must_be_object", {}
    required = spec[2]
    missing = [k for k in required if k not in args]
    if missing:
        props = (spec[1] or {}).get("properties", {})
        return ("missing_args:" + ",".join(missing),
                {"missing_fields": missing,
                 "schema": {k: props.get(k, {}) for k in missing},
                 "accepted_args": sorted(props.keys())})
    props = (spec[1] or {}).get("properties", {})
    for k, v in args.items():
        if k not in props:
            return "unexpected_arg:" + k
        t = props[k].get("type")
        py = {"string": str, "integer": int, "number": (int, float),
              "array": list, "object": dict, "boolean": bool}.get(t)
        if py and not isinstance(v, py):
            return ("bad_type:%s" % k, {"field": k, "expected": t,
                                        "accepted_args": sorted(props.keys())})
    return "", {}


def call_tool(name, args):
    tools = _import_tools()
    if name not in tools:
        return {"ok": False, "error": "unknown_tool", "version": VERSION, "remote": True}
    spec = tools[name]
    err, details = _validate_args(name, args, spec)
    if err:
        out = {"ok": False, "error": err, "version": VERSION, "remote": True}
        out.update(details)
        if err.startswith("missing_args"):
            out["hint"] = ("先调用 list_experiments（取 runs[].asset_id）或 "
                           "search_data_assets(kind='bag') 取得资产 ID 后重试")
        return out
    try:
        res = spec[0](args)
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e), "version": VERSION, "remote": True}
    if not isinstance(res, dict):
        return {"ok": False, "error": "tool_returned_non_object", "version": VERSION, "remote": True}
    if not res.get("ok") and not res.get("hint"):
        hints = {
            "query_sensor_data": "bag_path 需为 TsFile 目录（形如 outputs/<exp>/<table>），不是 .bag 文件；用 search_data_assets(kind='tsfile') 取得",
            "query_tsfile": "asset_id 必须是 tsfile: 前缀的资产；用 search_data_assets(kind='tsfile') 查询",
            "verify_data_integrity": "asset_id 需为 bag:/tsfile:/pcd: 前缀的资产 ID",
            "get_bag_info": "asset_id 需为 bag: 前缀；用 list_experiments 或 search_data_assets(kind='bag') 取得",
            "query_coverage": "先 list_maps 取 pcd: 资产，再传 asset_id",
        }
        if name in hints:
            res["hint"] = hints[name]
    # normalize: agent_tools style envelopes use status instead of ok
    if "ok" not in res:
        res["ok"] = res.get("status") == "OK"
    res.setdefault("version", VERSION)
    res["remote"] = True
    return res


def tool_schemas():
    tools = _import_tools()
    out = []
    for name, (fn, schema, required) in tools.items():
        out.append({"name": name, "description": fn.__doc__ or name,
                    "parameters": schema, "required": required})
    return out


# ---------------------------------------------------------------- http
def _auth(request):
    h = request.headers.get("Authorization", "")
    if not h.startswith("Bearer "):
        return False
    return secrets.compare_digest(h[7:], TOKEN)


async def health(request):
    return web.json_response({"ok": True, "service": VERSION, "time": time.time(),
                              "tools": len(_import_tools())})


async def tools_ep(request):
    if not _auth(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    return web.json_response({"ok": True, "version": VERSION, "tools": tool_schemas()})


async def rpc(request):
    if not _auth(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    body = await request.json()
    name = body.get("tool", "")
    args = body.get("args") or {}
    rid = body.get("request_id") or ""
    t0 = time.time()
    res = call_tool(name, args)
    rec = {"request_id": rid, "tool": name, "ok": res.get("ok"),
           "error": res.get("error"), "elapsed": round(time.time() - t0, 3), "t": time.time()}
    CALLS.append(rec)
    if len(CALLS) > MAX_CALLS:
        del CALLS[:-MAX_CALLS]
    res["request_id"] = rid
    res["server_elapsed_s"] = rec["elapsed"]
    return web.json_response(res)


async def calls_ep(request):
    if not _auth(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    return web.json_response({"ok": True, "calls": CALLS[-50:]})


def make_app():
    app = web.Application(client_max_size=MAX_BODY)
    app.router.add_get("/health", health)
    app.router.add_get("/tools", tools_ep)
    app.router.add_post("/rpc", rpc)
    app.router.add_get("/calls", calls_ep)
    return app


if __name__ == "__main__":
    print("robot tool server on 127.0.0.1:%d (token file: %s)" % (PORT, TOKEN_FILE), flush=True)
    web.run_app(make_app(), host="127.0.0.1", port=PORT, print=None)
