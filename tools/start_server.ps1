# EdgeEnglish 本地服务启动器（由 启动 EdgeEnglish.bat 调用）
# 所有中文提示都在这里输出，bat 只负责调用，避免代码页问题

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Write-Head {
  Write-Host ''
  Write-Host '  ============================================' -ForegroundColor DarkCyan
  Write-Host '     EdgeEnglish 本地词典服务' -ForegroundColor Cyan
  Write-Host '  ============================================' -ForegroundColor DarkCyan
  Write-Host ''
}

Write-Head

# 1. 找到 Python
$py = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $py) {
  Write-Host '  [错误] 没找到 python 命令。' -ForegroundColor Red
  Write-Host '         请安装 Python 并在安装时勾选 "Add python.exe to PATH"。' -ForegroundColor Yellow
  exit 1
}
Write-Host "  Python : $($py.Source)" -ForegroundColor Gray

# 2. 服务已在运行？
$already = $false
try {
  $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8766/health' -TimeoutSec 2 -UseBasicParsing
  if ($r.StatusCode -eq 200) { $already = $true }
} catch {}

if ($already) {
  Write-Host ''
  Write-Host '  服务已经在运行了，不需要重复启动。' -ForegroundColor Green
  Write-Host '  直接去 Edge 里双击单词试试就行。' -ForegroundColor Gray
  Write-Host ''
  exit 0
}

# 3. 词库没建就先建
if (-not (Test-Path 'server\data\ecdict.db')) {
  if (Test-Path 'data\ecdict.csv') {
    Write-Host '  检测到还没生成离线词库，正在生成（约 1-2 分钟）...' -ForegroundColor Yellow
    & python 'tools\build_dict.py'
  } else {
    Write-Host '  [提示] 没找到离线词库（server\data\ecdict.db）。' -ForegroundColor Yellow
    Write-Host '         现在只能用 AI 解释单词；想要离线秒查，请先运行：' -ForegroundColor Gray
    Write-Host '           node tools\download_ecdict.mjs' -ForegroundColor Gray
    Write-Host '           python tools\build_dict.py' -ForegroundColor Gray
    Write-Host ''
  }
}

# 4. 前台运行服务（关掉窗口 = 停止服务）
Write-Host '  正在启动服务，请保持本窗口开着...' -ForegroundColor Gray
Write-Host ''
& python 'server\server.py'
exit $LASTEXITCODE
