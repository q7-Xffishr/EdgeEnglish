# 停止 EdgeEnglish 本地服务（由 停止服务.bat 调用）

$ErrorActionPreference = 'Continue'

Write-Host ''
Write-Host '  正在查找占用 8766 端口的服务进程...' -ForegroundColor Gray

$pids = @()
try {
  $conns = Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction Stop
  $pids = @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
} catch {
  # 老系统没有 Get-NetTCPConnection，退回 netstat
  $lines = netstat -ano | Select-String ':8766\s'
  foreach ($l in $lines) {
    if ($l.Line -match 'LISTENING\s+(\d+)\s*$') { $pids += [int]$Matches[1] }
  }
  $pids = $pids | Sort-Object -Unique
}

if (-not $pids -or $pids.Count -eq 0) {
  Write-Host '  没有发现正在运行的服务。' -ForegroundColor Yellow
  Write-Host ''
  exit 0
}

foreach ($procId in $pids) {
  try {
    $p = Get-Process -Id $procId -ErrorAction Stop
    Write-Host ("  结束进程 {0} (PID {1})" -f $p.ProcessName, $procId) -ForegroundColor Gray
    Stop-Process -Id $procId -Force
  } catch {
    Write-Host "  PID $procId 结束失败：$($_.Exception.Message)" -ForegroundColor Red
  }
}

Start-Sleep -Seconds 1
try {
  $null = Invoke-WebRequest -Uri 'http://127.0.0.1:8766/health' -TimeoutSec 2 -UseBasicParsing
  Write-Host '  [注意] 端口仍在响应，可能还有其它进程在跑。' -ForegroundColor Yellow
} catch {
  Write-Host '  已停止。' -ForegroundColor Green
}
Write-Host ''
