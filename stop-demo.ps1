$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "正在停止 8787 端口上的服务 ..."

$conns = Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue
if (-not $conns) {
  Write-Host "8787 上没有监听进程，可能已经关掉了。"
} else {
  foreach ($processId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
    try {
      Stop-Process -Id $processId -Force
      Write-Host "已结束进程 $processId"
    } catch {
      Write-Host "结束进程 $processId 失败：$($_.Exception.Message)"
    }
  }
}

Write-Host "完成。"
Start-Sleep -Milliseconds 1200
