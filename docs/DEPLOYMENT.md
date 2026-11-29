# V1.0 部署说明

## 远程（Linux，一次性）

```bash
cd /opt/uav-inspect-agent
export PYTHONPATH=$PWD
nohup setsid /opt/conda/envs/tsfile_py310/bin/python tools/robot_tool_server.py \
  > /tmp/robot_tool.log 2>&1 < /dev/null &
# 工作台
P3_WEB_PORT=8765 nohup setsid /opt/conda/envs/tsfile_py310/bin/python -m p3_web.server \
  > /tmp/p3web.log 2>&1 < /dev/null &
# 令牌（0600，首次自动生成）
cat outputs/.robot_tool_token
```

## 本地（Windows）

```powershell
cd <本仓库>\agent
powershell -ExecutionPolicy Bypass -File start.ps1   # 检查环境→隧道→Agent→浏览器
powershell -ExecutionPolicy Bypass -File stop.ps1    # 仅停本地
```

`start.ps1` 做六件事：检查 python/ssh → 检查/拉起远程工具服务 → 取回令牌 →
建立 18766/18767 正向隧道 → 启动本地 Agent(18765) → 读模型配置并打开工作台。

## 端口

| 端口 | 位置 | 用途 |
|---|---|---|
| 18765 | 本地 | 统一入口（Agent + 反向代理） |
| 18766 | 本地→远程 | 机器人工具服务 |
| 18767 | 本地→远程 | 远程工作台 |
| 8765 | 远程 | p3_web |
| 11345 | 远程 | 隔离 ROS master（不影响平台 11311） |
