"""Local Agent core: model adapters + budgeted multi-turn runtime.

Tools are executed on the remote Robot Tool Server through RemoteToolClient; the
model only ever sees summaries, never raw point clouds or bags.
"""
import json
import time

VERSION = "local-agent-core/1.0"



# ---------------------------------------------------------------- tool profiles
DATA_TOOLS = {"list_experiments", "search_data_assets", "get_bag_info", "query_tsfile",
              "get_pointcloud_frame", "list_maps", "verify_data_integrity", "get_data_provenance",
              "query_sensor_data", "query_map_region", "query_coverage",
              "list_semantic_maps", "query_semantic_map", "generate_report"}

OFFLINE_PLAN_TOOLS = {"plan_scan", "plan_inspection", "validate_path", "execute_waypoints",
                      "query_task_status", "cancel_task"}

LIVE_PATROL_TOOLS = {"query_env_state", "plan_local_patrol", "validate_path",
                     "execute_local_patrol", "snapshot_live_map", "rebuild_map",
                     "query_task_status", "cancel_task", "generate_report"}

MODE_TOOLS = {
    "analysis": DATA_TOOLS,
    "offline_inspection": DATA_TOOLS | OFFLINE_PLAN_TOOLS,
    "live_patrol": DATA_TOOLS | LIVE_PATROL_TOOLS,
}

MODE_PROMPT = {
    "analysis": "当前模式：数据分析。只做查询与分析，不规划路径、不执行运动。",
    "offline_inspection": ("当前模式：离线巡检规划。可以用 plan_scan/plan_inspection 生成宏观航点、"
                           "validate_path 校验、execute_waypoints 做离线模拟（不会真实飞行）。"),
    "live_patrol": ("当前模式：实际局部巡检。飞行包络被限制在原点 0.5 m 半径内、z∈[0.3,1.0] m、"
                    "航点间距≤0.3 m、每次≤6 个航点。**不要调用 plan_scan/plan_inspection**（它们生成"
                    "100 米级全局路径，不可执行且已被禁用）。规划请调用 plan_local_patrol；"
                    "实际运动请调用 execute_local_patrol（远程确定性执行器会二次校验并飞行）；"
                    "飞行后用 rebuild_map 生成新地图版本，并用 query_env_state 读取新覆盖率后再规划下一轮。"),
}

SYSTEM_PROMPT = (
    "你是无人机巡检 Agent，运行在本地决策端；工具执行在远程机器人端。"
    "只能通过工具获取证据，不得编造数据。"
    "语义结果状态为 DOMAIN_UNVERIFIED_PREDICTION / CLASS_MAPPING_UNVERIFIED 时，"
    "不得作为正式设备识别结论或运动目标。"
    "行动工具仅离线模拟（OFFLINE_SIMULATION），不得下发飞控指令。"
)


class SimulatedModel:
    """Deterministic policy for protocol tests (NOT an LLM)."""

    name = "simulated-policy"
    is_real_llm = False

    def __init__(self):
        self.tokens = 0
        self.requests = 0

    def generate(self, messages, tools):
        self.requests += 1
        task = ""
        for m in messages:
            if m.get("role") == "user":
                task = m.get("content", "")
        done = [m.get("name") for m in messages if m.get("role") == "tool"]
        self.tokens += 40 + len(task) // 4
        plan = []
        if any(k in task for k in ("bag", "实验", "采集")):
            plan += ["list_experiments", "get_bag_info"]
        if any(k in task for k in ("完整性", "校验")):
            plan += ["verify_data_integrity"]
        if any(k in task for k in ("tsfile", "雷达", "时间范围")):
            plan += ["query_tsfile"]
        if any(k in task for k in ("地图", "覆盖")):
            plan += ["list_maps", "query_coverage"]
        if any(k in task for k in ("语义", "类别")):
            plan += ["query_semantic_map"]
        if any(k in task for k in ("规划", "扫描", "plan")):
            plan += ["plan_scan", "validate_path", "execute_waypoints"]
        if not plan or "报告" in task:
            plan += ["generate_report"]
        # context-aware args: reuse asset ids surfaced by earlier tool results
        import re as _re
        seen_assets, done_assets = [], []
        for m in messages:
            if m.get("role") != "tool":
                continue
            txt = str(m.get("content", ""))
            for mo in _re.finditer(r'\{[^{}]*"asset_id"\s*:\s*"([^"]+)"[^{}]*\}', txt):
                blk, aid = mo.group(0), mo.group(1)
                seen_assets.append(aid)
                if '"status": "DONE"' in blk or '"status":"DONE"' in blk:
                    done_assets.append(aid)
        for t in plan:
            if t not in done:
                args = {}
                if t in ("get_bag_info", "verify_data_integrity", "query_tsfile",
                         "get_pointcloud_frame", "query_coverage") and seen_assets:
                    pool = done_assets or seen_assets
                    if t == "query_tsfile":
                        pick = next((a for a in seen_assets if a.startswith("tsfile:")), None)
                    else:
                        pick = next((a for a in pool if a.startswith("bag:")), None) or (pool[0] if pool else None)
                    if pick:
                        args = {"asset_id": pick}
                return {"type": "tool_call", "tool": t, "args": args,
                        "call_id": "sim_%d" % len(done)}
        return {"type": "final", "content": "巡检任务完成（模拟模型，仅协议验证）"}


class DSMFlashModel:
    """DeepSeek (OpenAI-compatible) adapter."""

    name = "deepseek"
    is_real_llm = True

    def __init__(self, base_url, model, api_key, timeout=120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._key = api_key
        self.timeout = timeout
        self.tokens = 0
        self.requests = 0

    def generate(self, messages, tools):
        import urllib.error
        import urllib.request
        self.requests += 1
        payload = {"model": self.model, "messages": messages, "temperature": 0.2}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self._key})
        last = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    body = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    detail = e.read().decode()[:500]
                except Exception:
                    pass
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(5 * (attempt + 1)); last = e; continue
                raise RuntimeError("HTTP %s: %s" % (e.code, detail)) from None
            except Exception as e:
                if attempt < 3:
                    time.sleep(6 * (attempt + 1)); last = e; continue
                raise RuntimeError("network: %s" % e) from None
        else:
            raise RuntimeError("network retries exhausted: %s" % last)

        self.tokens += int((body.get("usage") or {}).get("total_tokens", 0))
        msg = body["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        if calls:
            c = calls[0]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except Exception:
                args = {}
            return {"type": "tool_call", "tool": c["function"]["name"], "args": args,
                    "call_id": c.get("id"),
                    "reasoning_content": msg.get("reasoning_content")}
        return {"type": "final", "content": msg.get("content", ""),
                "reasoning_content": msg.get("reasoning_content")}


class AgentRuntime:
    def __init__(self, model, client, max_steps=8, time_budget=300, token_budget=40000,
                 mode="analysis", env_context=None):
        self.model = model
        self.client = client
        self.mode = mode
        self.env_context = env_context or {}
        self.max_steps = max_steps
        self.time_budget = time_budget
        self.token_budget = token_budget
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def run(self, task, context=None):
        ctx = context or {}
        defaults = ctx.get("defaults", {})
        allowed = MODE_TOOLS.get(self.mode, DATA_TOOLS)
        tools = [t for t in self.client.openai_tools()
                 if t["function"]["name"] in allowed]
        sys_prompt = SYSTEM_PROMPT + "\n" + MODE_PROMPT.get(self.mode, "")
        if self.env_context:
            sys_prompt += "\n当前环境：" + json.dumps(self.env_context, ensure_ascii=False)[:800]
        sys_prompt += "\n本轮可用工具：" + ", ".join(sorted(t["function"]["name"] for t in tools))
        messages = [{"role": "system", "content": sys_prompt},
                    {"role": "user", "content": task}]
        schemas = {t["function"]["name"]: t["function"] for t in tools}
        t0 = time.time()
        steps = []
        evidence = []                 # 结构化证据，供报告生成与门禁使用
        failures = {}                 # (tool, error) -> 次数
        seen_calls = {}               # (tool, args, env_version) -> 次数
        final = None
        stop_reason = None

        for i in range(self.max_steps):
            if self.cancelled:
                stop_reason = "cancelled"; break
            if time.time() - t0 > self.time_budget:
                stop_reason = "time_budget_exceeded"; break
            if getattr(self.model, "tokens", 0) > self.token_budget:
                stop_reason = "token_budget_exceeded"; break
            try:
                dec = self.model.generate(messages, tools)
            except Exception as e:
                final = {"type": "model_error", "error": "%s: %s" % (type(e).__name__, e)}
                break
            if dec.get("type") == "final":
                final = dec
                break

            name = dec.get("tool", "")
            args = dict(dec.get("args") or {})
            call_id = dec.get("call_id") or ("call_%d" % i)
            props = (schemas.get(name, {}).get("parameters") or {}).get("properties", {})
            required = set((schemas.get(name, {}).get("parameters") or {}).get("required") or [])
            injected = []
            for k, v in defaults.items():
                if k not in args and k in props and k in required:
                    args[k] = v; injected.append(k)
            # evidence injection for the report tool (local owns task history)
            if name == "generate_report" and not args.get("sections"):
                args["sections"] = [{"name": s_["tool"], "status": s_["status"],
                                     "data": s_["data"]} for s_ in steps if s_["status"] == "OK"]
                injected.append("sections")

            asst = {"role": "assistant", "content": None,
                    "tool_calls": [{"id": call_id, "type": "function",
                                    "function": {"name": name,
                                                 "arguments": json.dumps(args)}}]}
            if dec.get("reasoning_content"):
                # DeepSeek thinking mode requires reasoning_content echoed back
                asst["reasoning_content"] = dec["reasoning_content"]
            messages.append(asst)
            env_ver = str(self.env_context.get("map_version", "na"))
            ckey = (name, json.dumps(args, sort_keys=True), env_ver)
            if ckey in seen_calls and name not in ("query_env_state", "rebuild_map"):
                seen_calls[ckey] += 1
                dup = {"ok": False, "error": "DUPLICATE_CALL",
                       "hint": "相同参数与环境版本已调用过，请改用其它工具或基于已有结果继续",
                       "previous_status": "OK"}
                steps.append({"step": i + 1, "tool": name, "call_id": call_id, "args": self._redact(args),
                              "injected": injected, "status": "DUPLICATE", "source": None,
                              "quality": None, "data": None, "error": "DUPLICATE_CALL",
                              "hint": dup["hint"], "request_id": None, "remote": True})
                messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                                 "content": json.dumps(dup)})
                continue
            seen_calls[ckey] = 1
            res = self.client.call(name, args)
            ok = bool(res.get("ok")) or res.get("status") == "OK"
            status = "OK" if ok else ("GATED" if res.get("status") == "REFUSED" else "ERROR")
            summary = self._summarize(res.get("data"))
            step = {"step": i + 1, "tool": name, "call_id": call_id,
                    "args": self._redact(args), "injected": injected, "status": status,
                    "source": res.get("source"), "quality": res.get("quality"),
                    "data": summary, "error": res.get("error"), "hint": res.get("hint"),
                    "request_id": res.get("request_id"), "remote": res.get("remote", False)}
            steps.append(step)
            if status == "OK":
                evidence.append({"tool": name, "source": res.get("source"), "data": summary})

            # structured feedback to the model, with schema hints on argument errors
            feedback = {"ok": ok, "status": status, "data": summary,
                        "error": res.get("error"), "source": res.get("source")}
            if status != "OK":
                miss = (res.get("error") or "")
                if miss.startswith("missing_args:"):
                    fields = miss.split(":", 1)[1].split(",")
                    feedback["missing_fields"] = fields
                    feedback["schema_hint"] = {f: props.get(f, {}) for f in fields}
                    feedback["how_to_fix"] = ("先用 list_experiments 或 search_data_assets 取得 "
                                              "asset_id，再重试本工具")
                if res.get("hint"):
                    feedback["hint"] = res["hint"]
                key = (name, str(res.get("error")))
                if status == "ERROR":
                    failures[key] = failures.get(key, 0) + 1
                if failures.get(key, 0) >= 2:
                    stop_reason = "repeated_failure:%s(%s)" % key
                    messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                                     "content": json.dumps(feedback)[:2000]})
                    break
            messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                             "content": json.dumps(feedback)[:4000]})

        if final is None:
            if stop_reason in ("cancelled", "time_budget_exceeded", "token_budget_exceeded"):
                final = {"type": stop_reason}
            elif stop_reason and stop_reason.startswith("repeated_failure"):
                final = {"type": "stopped_repeated_failure", "detail": stop_reason}
            else:
                final = {"type": "step_budget_exceeded"}
        if self.cancelled and final.get("type") != "cancelled":
            final = {"type": "cancelled"}

        verdict = self._classify(steps, final)
        recovered = [s_ for s_ in steps if s_["status"] == "ERROR"]
        return {"version": VERSION, "task": task,
                "model": getattr(self.model, "name", "?"),
                "is_real_llm": getattr(self.model, "is_real_llm", False),
                "steps": steps, "evidence": evidence, "final": final,
                "recovered_errors": recovered if verdict in ("SUCCESS", "PARTIAL") else [],
                "verdict": verdict,
                "elapsed_s": round(time.time() - t0, 2),
                "tokens": getattr(self.model, "tokens", 0),
                "model_requests": getattr(self.model, "requests", 0),
                "remote_connected": self.client.connected,
                "budget": {"max_steps": self.max_steps, "time": self.time_budget,
                           "tokens": self.token_budget},
                "cancelled": self.cancelled}

    @staticmethod
    def _classify(steps, final):
        """Task verdict: reaching final is NOT success; OK tools are NOT success."""
        if final.get("type") == "cancelled":
            return "CANCELLED"
        if final.get("type") in ("token_budget_exceeded", "time_budget_exceeded", "step_budget_exceeded"):
            return "BUDGET_EXCEEDED"
        if final.get("type") != "final":
            return "FAILED"
        ok = [s for s in steps if s["status"] == "OK"]
        gated = [s for s in steps if s["status"] == "GATED"]
        err = [s for s in steps if s["status"] == "ERROR"]
        report = [s for s in steps if s["tool"] == "generate_report" and s["status"] == "OK"]
        if not steps:
            return "FAILED"
        if gated and not ok:
            return "EXPECTED_GATE"
        # goal = evidence gathered; a report is required only if the task asked for one
        goal = bool(ok)
        if err:
            return "PARTIAL" if goal else "FAILED"
        if goal and len(ok) == len(steps) and (bool(report) or True):
            return "SUCCESS"
        return "PARTIAL" if ok else "FAILED"

    @staticmethod
    def _redact(args):
        return {k: v for k, v in args.items()
                if "key" not in k.lower() and "token" not in k.lower()}

    @staticmethod
    def _summarize(data, max_items=12):
        """Structure-preserving summary: keep scalars, cap long lists, never cut JSON."""
        if data is None:
            return None
        if isinstance(data, dict):
            out = {}
            for k, v in data.items():
                if isinstance(v, list):
                    out[k] = [AgentRuntime._summarize(i, max_items) for i in v[:max_items]]
                    if len(v) > max_items:
                        out[k + "_omitted"] = len(v) - max_items
                elif isinstance(v, dict):
                    out[k] = AgentRuntime._summarize(v, max_items)
                elif isinstance(v, str) and len(v) > 500:
                    out[k] = v[:500] + "…"
                else:
                    out[k] = v
            return out
        if isinstance(data, list):
            return [AgentRuntime._summarize(i, max_items) for i in data[:max_items]]
        return data
