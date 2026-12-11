param(
  [switch]$NoHold,
  [switch]$NoBrowser,
  [switch]$PublicDemo
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$env:PATH = (Join-Path $root 'tools\ffmpeg\bin') + ';' + $env:PATH

$port = 8787
$url = "http://127.0.0.1:$port/react/group-buy"

if ($PublicDemo) {
  # Public demo uses a synthetic merchant and isolated runtime data. It must
  # never read the maintainer's local data directory or credentials.
  $env:LIGHT_MATRIX_PUBLIC_DEMO = '1'
  $env:APP_DATA_DIR = Join-Path $root 'runtime\public-demo'
}

function Test-Port {
  param([int]$p)
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $client.Connect('127.0.0.1', $p)
    $client.Close()
    return $true
  } catch {
    return $false
  }
}

function Pause-IfNeeded {
  if (-not $NoHold) { Write-Host ""; Read-Host "按回车关闭这个窗口" | Out-Null }
}

Write-Host "==============================================="
Write-Host "  光影矩阵 - 演示启动"
Write-Host "==============================================="
Write-Host ""

if ($PublicDemo) {
  Write-Host "  模式：公开演示（虚构数据、免登录）" -ForegroundColor Cyan
  Write-Host ""
}

if (Test-Port $port) {
  Write-Host "8787 已在运行，直接打开页面。" -ForegroundColor Yellow
} else {
  $python = (Get-Command python -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1).Source
  if (-not $python) {
    Write-Host "找不到 python，无法启动服务。" -ForegroundColor Red
    Write-Host "请确认已安装 Python，或在命令行里能执行 python --version。"
    Pause-IfNeeded
    exit 1
  }

  Write-Host "[1/3] 启动服务：$python server.py"
  Start-Process -FilePath $python -ArgumentList 'server.py' -WorkingDirectory $root -WindowStyle Minimized

  Write-Host "[2/3] 等待端口就绪 ..."
  $ready = $false
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 800
    if (Test-Port $port) { $ready = $true; break }
  }
  if (-not $ready) {
    Write-Host "[X] 服务 30 秒内未监听 8787。" -ForegroundColor Red
    Write-Host "请看那个最小化的窗口里的报错，或在命令行手动执行：python server.py"
    Pause-IfNeeded
    exit 1
  }
  Write-Host "      端口就绪。"
}

if (-not $NoBrowser) {
  Write-Host "[3/3] 打开浏览器 ..."
  Start-Process $url
}

Write-Host ""
Write-Host "  地址：$url"
if ($PublicDemo) {
  Write-Host "  已使用虚构演示商家自动进入工作台。"
}
Write-Host ""
Write-Host "  提示：不要把最小化的服务窗口关掉；结束演示请运行 stop-demo.cmd"
Pause-IfNeeded
