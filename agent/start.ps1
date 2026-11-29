# UAV-015-R3 本地一键启动：SSH 正向隧道 + 本地 Agent 服务 + 统一入口
# 用法:  powershell -ExecutionPolicy Bypass -File start.ps1
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Cfg  = Join-Path $Here "config"
New-Item -ItemType Directory -Force -Path $Cfg | Out-Null

$SshHost      = $env:UAV_SSH_HOST      # e.g. "my-robot-host"
$RemoteRoot   = if ($env:UAV_REMOTE_ROOT) { $env:UAV_REMOTE_ROOT } else { "/opt/uav-inspect-agent" }
$RemoteTool   = "18766"
$RemoteWeb    = "8765"
$LocalTool    = 18766      # 本地监听 -> 远程工具服务
$LocalWeb     = 18767      # 本地监听 -> 远程工作台
$LocalAgent   = 18765      # 统一入口（Owner 现有地址）

Write-Host "== 1/6 检查本地环境 ==" -ForegroundColor Cyan
$py = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $py) { Write-Host "未找到 python，请先安装 Python 3.10+" -ForegroundColor Red; exit 1 }
Write-Host ("python: " + $py.Source)
$ssh = (Get-Command ssh -ErrorAction SilentlyContinue)
if (-not $ssh) { Write-Host "未找到 ssh 客户端" -ForegroundColor Red; exit 1 }

Write-Host "== 2/6 检查远程工具服务 ==" -ForegroundColor Cyan
$remoteHealth = ssh -o BatchMode=yes -o ConnectTimeout=15 $SshHost "curl -s --max-time 5 http://127.0.0.1:$RemoteTool/health" 2>$null
if (-not $remoteHealth) {
  Write-Host "远程工具服务未运行，尝试启动…" -ForegroundColor Yellow
  ssh -o BatchMode=yes $SshHost "cd $RemoteRoot && PYTHONPATH=`$PWD nohup setsid /opt/conda/envs/tsfile_py310/bin/python tools/robot_tool_server.py > /tmp/robot_tool.log 2>&1 < /dev/null & disown; sleep 4; curl -s --max-time 5 http://127.0.0.1:$RemoteTool/health"
}
Write-Host ("remote health: " + $remoteHealth)

Write-Host "== 3/6 取回工具服务令牌（仅存本地）==" -ForegroundColor Cyan
$tok = ssh -o BatchMode=yes $SshHost "cat $RemoteRoot/outputs/.robot_tool_token" 2>$null
if ($tok) {
  [System.IO.File]::WriteAllText((Join-Path $Cfg "robot_tool_token.txt"), $tok.Trim())
  Write-Host "token 已同步到本地 config/robot_tool_token.txt"
} else {
  Write-Host "警告：未能取得令牌，远程工具调用将被拒绝" -ForegroundColor Yellow
}

Write-Host "== 4/6 建立 SSH 正向隧道 ==" -ForegroundColor Cyan
Get-Process ssh -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*$LocalTool*" } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Process ssh -ArgumentList "-N","-o","ExitOnForwardFailure=yes","-L","${LocalTool}:127.0.0.1:${RemoteTool}","-L","${LocalWeb}:127.0.0.1:${RemoteWeb}",$SshHost -WindowStyle Hidden
Start-Sleep -Seconds 3
Write-Host "隧道: 127.0.0.1:$LocalTool -> remote:$RemoteTool ; 127.0.0.1:$LocalWeb -> remote:$RemoteWeb"

Write-Host "== 5/6 启动本地 Agent 服务 ==" -ForegroundColor Cyan
$env:LOCAL_AGENT_PORT = "$LocalAgent"
$env:ROBOT_TOOL_TOKEN = $tok
Start-Process -FilePath $py.Source -ArgumentList (Join-Path $Here "server.py") -WorkingDirectory $Here -WindowStyle Hidden
Start-Sleep -Seconds 2

Write-Host "== 6/6 检查模型配置并打开工作台 ==" -ForegroundColor Cyan
try {
  $cfg = Invoke-RestMethod -Uri "http://127.0.0.1:$LocalAgent/api/agent/config" -TimeoutSec 10
  Write-Host ("模型状态: " + $cfg.data.state + " | 模式: " + $cfg.data.mode + " | 密钥: " + $(if ($cfg.data.api_key_set) {"已保存(DPAPI)"} else {"未保存"}))
  if ($cfg.data.state -eq "UNCONFIGURED") {
    Write-Host "请在打开的页面「模型配置」中填写 Base URL / Model / API Key 并保存。" -ForegroundColor Yellow
  }
} catch {
  Write-Host "本地 Agent 未响应，请检查控制台" -ForegroundColor Red
}
Start-Process "http://127.0.0.1:$LocalAgent/agent"
Write-Host "`n统一入口: http://127.0.0.1:$LocalAgent/  （其他页面经隧道访问远程工作台）" -ForegroundColor Green
