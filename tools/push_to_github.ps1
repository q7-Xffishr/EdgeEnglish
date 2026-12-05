param(
  [Parameter(Mandatory = $true)][string]$RepoUrl,
  [string]$Branch = 'main'
)

# 把当前仓库推送到 GitHub
#   powershell -File tools\push_to_github.ps1 -RepoUrl https://github.com/<你>/EdgeEnglish
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "[1/4] 检查工作区..." -ForegroundColor Gray
$dirty = git status --porcelain
if ($dirty) {
  Write-Host "  工作区有未提交改动，先提交：" -ForegroundColor Yellow
  $dirty | ForEach-Object { Write-Host "    $_" }
  throw "请先提交或还原这些改动再推送"
}
Write-Host "  干净 ✅" -ForegroundColor Green

Write-Host "[2/4] 配置远程仓库..." -ForegroundColor Gray
$existing = git remote
if ($existing -contains 'origin') {
  git remote set-url origin $RepoUrl
} else {
  git remote add origin $RepoUrl
}
git remote -v | ForEach-Object { Write-Host "  $_" }

Write-Host "[3/4] 确认分支为 $Branch ..." -ForegroundColor Gray
$current = git branch --show-current
if ($current -ne $Branch) {
  git branch -M $Branch
  Write-Host "  已重命名为 $Branch" -ForegroundColor Gray
} else {
  Write-Host "  已是 $Branch ✅" -ForegroundColor Green
}

Write-Host "[4/4] 推送..." -ForegroundColor Gray
git push -u origin $Branch
if ($LASTEXITCODE -ne 0) {
  Write-Host ""
  Write-Host "推送失败。常见原因：" -ForegroundColor Yellow
  Write-Host "  1) 仓库地址写错或仓库不存在"
  Write-Host "  2) 没有登录凭据 —— 会在浏览器弹一次 GitHub 登录，授权后重试"
  Write-Host "  3) 远程仓库不是空的（建仓库时勾了 README/license）"
  exit 1
}

Write-Host ""
Write-Host "✅ 已推送完成" -ForegroundColor Green
git -c core.quotepath=false log --oneline -3
Write-Host ""
Write-Host "仓库主页：$($RepoUrl -replace '\.git$','')" -ForegroundColor Cyan
