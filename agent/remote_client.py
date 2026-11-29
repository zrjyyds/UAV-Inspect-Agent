"""RemoteToolClient - talks to the Linux Robot Tool Server over an SSH tunnel.

Pure stdlib. Every call carries a request id, respects a timeout, and turns a
transport failure into an explicit REMOTE_UNAVAILABLE result (never a silent
success).
"""
import itertools
import json
import socket
import threading
import time
import urllib.error
import urllib.request

REQUEST_TIMEOUT = 120
_counter = itertools.count(1)
_lock = threading.Lock()


class RemoteUnavailable(Exception):
    pass


class RemoteToolClient:
    def __init__(self, base_url="http://127.0.0.1:18766", token="", timeout=REQUEST_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._schemas = None
        self.last_error = None
        self.connected = False

    # ---------------------------------------------------------------- transport
    def _request(self, method, path, payload=None):
        url = self.base_url + path
        data = None
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode()[:300]
            except Exception:
                pass
            if e.code == 401:
                raise RemoteUnavailable("unauthorized (token mismatch)")
            raise RemoteUnavailable("http %s: %s" % (e.code, body))
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
            raise RemoteUnavailable("cannot reach robot tool server: %s" % e)

    # ---------------------------------------------------------------- api
    def health(self):
        try:
            r = self._request("GET", "/health")
            self.connected = bool(r.get("ok"))
            return r
        except RemoteUnavailable as e:
            self.connected = False
            self.last_error = str(e)
            return {"ok": False, "error": str(e)}

    def sync_tools(self):
        r = self._request("GET", "/tools")
        if not r.get("ok"):
            raise RemoteUnavailable(r.get("error", "tool_sync_failed"))
        self._schemas = r["tools"]
        self.connected = True
        return self._schemas

    @property
    def schemas(self):
        return self._schemas

    def call(self, name, args, timeout=None):
        rid = "req-%d" % next(_counter)
        old = self.timeout
        if timeout:
            self.timeout = timeout
        try:
            r = self._request("POST", "/rpc", {"tool": name, "args": args or {},
                                               "request_id": rid})
            r.setdefault("request_id", rid)
            self.connected = True
            return r
        except RemoteUnavailable as e:
            self.connected = False
            self.last_error = str(e)
            return {"ok": False, "error": "REMOTE_UNAVAILABLE", "detail": str(e),
                    "request_id": rid, "source": self.base_url}
        finally:
            self.timeout = old

    def openai_tools(self):
        """Tool schemas in OpenAI function-calling shape."""
        return [{"type": "function",
                 "function": {"name": t["name"],
                              "description": t.get("description") or t["name"],
                              "parameters": t.get("parameters") or {"type": "object", "properties": {}}}}
                for t in (self._schemas or [])]
