"""Local model configuration store with Windows DPAPI protection for the API key.

Honest limitation: DPAPI ties the ciphertext to the current Windows user account;
it is real OS-backed protection (not fake encryption), but it does not defend
against that same user account being compromised.
"""
import base64
import ctypes
import ctypes.wintypes as wt
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config", "model_config.json")
SECRET_PATH = os.path.join(HERE, "config", "model_secret.dpapi")

DEFAULTS = {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "timeout": 120,
    "max_steps": 8,
    "token_budget": 40000,
    "last_test": None,
    "last_test_ok": None,
    "fc_verified": False,
    "remote_tool_url": "http://127.0.0.1:18766",
    "remote_web_url": "http://127.0.0.1:18767",
}


# ---------------------------------------------------------------- DPAPI
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def dpapi_protect(plain: str) -> str:
    if os.name != "nt":
        raise RuntimeError("DPAPI requires Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in, keep = _blob(plain.encode("utf-8"))
    blob_out = _DATA_BLOB()
    ok = crypt32.CryptProtectData(ctypes.byref(blob_in), "uav-agent-key", None, None,
                                  None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptProtectData failed: %s" % ctypes.GetLastError())
    try:
        raw = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        return base64.b64encode(raw).decode("ascii")
    finally:
        kernel32.LocalFree(blob_out.pbData)


def dpapi_unprotect(b64: str) -> str:
    if os.name != "nt":
        raise RuntimeError("DPAPI requires Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in, keep = _blob(base64.b64decode(b64))
    blob_out = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                    ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData).decode("utf-8")
    finally:
        kernel32.LocalFree(blob_out.pbData)


# ---------------------------------------------------------------- store
def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def load():
    cfg = dict(DEFAULTS)
    cfg.update(_read_json(CONFIG_PATH))
    cfg["api_key"] = ""
    if os.path.exists(SECRET_PATH):
        try:
            with open(SECRET_PATH, "r", encoding="ascii") as f:
                cfg["api_key"] = dpapi_unprotect(f.read().strip())
        except Exception:
            cfg["api_key"] = ""
    return cfg


def save(updates):
    cfg = load()
    for k in ("provider", "base_url", "model", "timeout", "max_steps",
              "token_budget", "remote_tool_url", "remote_web_url"):
        if k in updates and updates[k] not in (None, ""):
            cfg[k] = updates[k]
    if "base_url" in updates and updates["base_url"] == "":
        cfg["base_url"] = ""
    if "model" in updates and updates["model"] == "":
        cfg["model"] = ""
    if updates.get("api_key"):
        os.makedirs(os.path.dirname(SECRET_PATH), exist_ok=True)
        with open(SECRET_PATH, "w", encoding="ascii") as f:
            f.write(dpapi_protect(str(updates["api_key"])))
    if updates.get("clear_key"):
        try:
            os.unlink(SECRET_PATH)
        except OSError:
            pass
        cfg["api_key"] = ""
    if updates.get("clear_all"):
        for p in (CONFIG_PATH, SECRET_PATH):
            try:
                os.unlink(p)
            except OSError:
                pass
        return dict(DEFAULTS, api_key="")
    cfg["last_test"] = None
    cfg["last_test_ok"] = None
    cfg["fc_verified"] = False
    _write_json(CONFIG_PATH, {k: cfg[k] for k in DEFAULTS})
    return cfg


def record_test(ok, fc=False):
    cfg = load()
    cfg["last_test"] = __import__("time").time()
    cfg["last_test_ok"] = bool(ok)
    cfg["fc_verified"] = bool(fc)
    _write_json(CONFIG_PATH, {k: cfg[k] for k in DEFAULTS})
    return cfg


def sanitize(cfg):
    configured = bool(cfg.get("base_url") and cfg.get("model"))
    key_set = bool(cfg.get("api_key"))
    if not configured or not key_set:
        state = "UNCONFIGURED"
    elif cfg.get("fc_verified"):
        state = "FC_VERIFIED"
    elif cfg.get("last_test_ok"):
        state = "CONNECTED"
    elif cfg.get("last_test_ok") is False:
        state = "CONNECTION_ERROR"
    else:
        state = "CONFIGURED_UNTESTED"
    return {"provider": cfg.get("provider"), "base_url": cfg.get("base_url"),
            "model": cfg.get("model"), "timeout": cfg.get("timeout"),
            "max_steps": cfg.get("max_steps"), "token_budget": cfg.get("token_budget"),
            "remote_tool_url": cfg.get("remote_tool_url"),
            "remote_web_url": cfg.get("remote_web_url"),
            "api_key_set": key_set, "mode": "real" if (configured and key_set) else "simulated",
            "state": state, "last_test": cfg.get("last_test"),
            "last_test_ok": cfg.get("last_test_ok"),
            "fc_verified": bool(cfg.get("fc_verified")),
            "secret_backend": "windows-dpapi" if os.name == "nt" else "unavailable"}
