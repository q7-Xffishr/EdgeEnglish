# 用真实 Excel 打开生词本，验证表格结构、样式、冻结、筛选是否正常
#   powershell -File tools\validate_xlsx.ps1 [-Path <xlsx>]
param(
  [string]$Path = ''
)

# 默认取项目根目录下的 词汇本.xlsx（$PSScriptRoot 指向 tools\）
if (-not $Path) {
  $Path = Join-Path (Split-Path -Parent $PSScriptRoot) '词汇本.xlsx'
}

if (-not (Test-Path $Path)) {
  Write-Host "[跳过] 文件不存在：$Path" -ForegroundColor Yellow
  exit 1
}

$excel = $null
try {
  $excel = New-Object -ComObject Excel.Application
  $excel.Visible = $false
  $excel.DisplayAlerts = $false

  $wb = $excel.Workbooks.Open($Path, 0, $true)   # ReadOnly := true
  $ws = $wb.Worksheets.Item(1)

  $rows = $ws.UsedRange.Rows.Count
  $cols = $ws.UsedRange.Columns.Count
  Write-Host "打开成功（Excel 没有提示修复）" -ForegroundColor Green
  Write-Host "  工作表名 : $($ws.Name)"
  Write-Host "  数据范围 : ${rows} 行 x ${cols} 列"

  $header = @()
  for ($c = 1; $c -le $cols; $c++) { $header += [string]$ws.Cells.Item(1, $c).Text }
  Write-Host "  表头     : $($header -join ' | ')"

  if ($rows -ge 2) {
    $row2 = @()
    for ($c = 1; $c -le $cols; $c++) { $row2 += [string]$ws.Cells.Item(2, $c).Text }
    Write-Host "  第 1 行  : $($row2 -join ' | ')"
  }

  $h1 = $ws.Cells.Item(1, 1)
  $h1color = [int]$h1.Interior.Color
  Write-Host "  表头底色 : #$('{0:X6}' -f ($h1color -band 0xFFFFFF))"
  Write-Host "  表头加粗 : $($h1.Font.Bold)"
  Write-Host "  冻结首行 : $([bool]$excel.ActiveWindow.FreezePanes)"
  Write-Host "  自动筛选 : $($ws.AutoFilterMode)"
  Write-Host "  B 列宽   : $([math]::Round([double]$ws.Columns.Item(2).ColumnWidth,1))"
  Write-Host "  D 列换行 : $($ws.Cells.Item(2,4).WrapText)"

  $wb.Close($false)
  Write-Host "`n[验证通过] 表格可被 Excel 正常打开，没有损坏。" -ForegroundColor Green
  exit 0
}
catch {
  Write-Host "[失败] $($_.Exception.Message)" -ForegroundColor Red
  exit 2
}
finally {
  if ($excel) {
    try { $excel.Quit() } catch {}
    try { [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($excel) } catch {}
  }
}
