# 在「启动」文件夹里创建/删除开机自启快捷方式
#   powershell -File make_startup.ps1 -Action add
#   powershell -File make_startup.ps1 -Action remove
param(
  [ValidateSet('add', 'remove')]
  [string]$Action = 'add',
  [string]$StartupDir = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

if (-not $StartupDir) { $StartupDir = [Environment]::GetFolderPath('Startup') }
if (-not (Test-Path $StartupDir)) { New-Item -ItemType Directory -Path $StartupDir -Force | Out-Null }

$lnkPath = Join-Path $StartupDir 'EdgeEnglish 本地服务.lnk'
$vbs = Join-Path $root '后台静默启动.vbs'

if ($Action -eq 'remove') {
  if (Test-Path $lnkPath) {
    Remove-Item $lnkPath -Force
    Write-Host "[已取消] 删除了开机启动项：$lnkPath" -ForegroundColor Yellow
  } else {
    Write-Host "[无需操作] 没有找到开机启动项。" -ForegroundColor Gray
  }
  exit 0
}

if (-not (Test-Path $vbs)) {
  Write-Host "[错误] 找不到 后台静默启动.vbs，请确认项目文件完整。" -ForegroundColor Red
  exit 1
}

$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnkPath)
$sc.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
$sc.Arguments = '"' + $vbs + '"'
$sc.WorkingDirectory = $root
$sc.Description = 'EdgeEnglish 划词词典本地服务（开机静默启动）'
$sc.IconLocation = "$env:SystemRoot\System32\shell32.dll,14"
$sc.Save()

Write-Host "[成功] 已创建开机启动项：" -ForegroundColor Green
Write-Host "        $lnkPath"
Write-Host "        指向：$vbs"
Write-Host ""
Write-Host "下次开机后本地服务会自动在后台运行。" -ForegroundColor Gray
