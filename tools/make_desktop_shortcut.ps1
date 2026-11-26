param(
  [ValidateSet('add', 'remove')]
  [string]$Action = 'add',
  [string]$DesktopDir = ''
)

$ErrorActionPreference = 'Stop'
# $PSScriptRoot = ...\EdgeEnglish\tools
$root = Split-Path -Parent $PSScriptRoot

if (-not $DesktopDir) { $DesktopDir = [Environment]::GetFolderPath('Desktop') }
if (-not (Test-Path $DesktopDir)) { New-Item -ItemType Directory -Path $DesktopDir -Force | Out-Null }

$lnkPath = Join-Path $DesktopDir 'EdgeEnglish 桌面词典.lnk'
$vbs = Join-Path $root '桌面词典.vbs'

if ($Action -eq 'remove') {
  if (Test-Path $lnkPath) {
    Remove-Item $lnkPath -Force
    Write-Host "[已移除] $lnkPath" -ForegroundColor Yellow
  } else {
    Write-Host "[无需操作] 桌面上没有这个快捷方式。" -ForegroundColor Gray
  }
  exit 0
}

if (-not (Test-Path $vbs)) {
  Write-Host "[错误] 找不到 桌面词典.vbs" -ForegroundColor Red
  exit 1
}

$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnkPath)
$sc.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
$sc.Arguments = '"' + $vbs + '"'
$sc.WorkingDirectory = $root
$sc.Description = 'EdgeEnglish 桌面词典（中英互译 · 划词 · 生词本 · Anki）'
$icoPath = Join-Path $root 'extension\icons\dict.ico'
if (Test-Path $icoPath) {
  $sc.IconLocation = "$icoPath,0"
} else {
  $sc.IconLocation = "$env:SystemRoot\System32\shell32.dll,167"
}
$sc.Save()

Write-Host "[成功] 已在桌面创建快捷方式：" -ForegroundColor Green
Write-Host "        $lnkPath"
Write-Host ""
Write-Host "双击它即可打开桌面词典；Ctrl+Alt+E 随时唤起。" -ForegroundColor Gray
