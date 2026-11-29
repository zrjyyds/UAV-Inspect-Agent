# UAV-015-R3 本地一键停止：本地 Agent 服务 + SSH 隧道
# 只清理本项目进程，不触碰远程服务与平台基础设施
$ErrorActionPreference = "SilentlyContinue"
$LocalAgent = 18765
$LocalTool  = 18766
$LocalWeb   = 18767

Write-Host "== 停止本地 Agent 服务 ==" -ForegroundColor Cyan
$conns = Get-NetTCPConnection -LocalPort $LocalAgent -State Listen -ErrorAction SilentlyContinue
foreach ($c in $conns) {
  $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
  if ($p -and $p.ProcessName -like "python*") {
    Write-Host ("停止 python pid=" + $p.Id)
    Stop-Process -Id $p.Id -Force
  }
}

Write-Host "== 停止 SSH 隧道 ==" -ForegroundColor Cyan
Get-CimInstance Win32_Process -Filter "Name='ssh.exe'" | Where-Object {
  $_.CommandLine -match "$LocalTool|$LocalWeb"
} | ForEach-Object {
  Write-Host ("停止 ssh pid=" + $_.ProcessId)
  Stop-Process -Id $_.ProcessId -Force
}

Start-Sleep -Seconds 1
Write-Host "本地已停止。远程工具服务与工作台仍在运行（未触碰）。" -ForegroundColor Green
