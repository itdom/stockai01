$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

python -m PyInstaller `
  --noconfirm `
  --clean `
  --onedir `
  --name StockRanker `
  --add-data "templates;templates" `
  --add-data "static;static" `
  stock_ranker_launcher.py

$appDir = Join-Path $root "dist\StockRanker"
New-Item -ItemType Directory -Force -Path (Join-Path $appDir "data") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $appDir "output") | Out-Null

Copy-Item -Force (Join-Path $root "data\stock_rank.db") (Join-Path $appDir "data\stock_rank.db")
Copy-Item -Force (Join-Path $root "output\run_summary.json") (Join-Path $appDir "output\run_summary.json")
Copy-Item -Force (Join-Path $root "output\early_heating.json") (Join-Path $appDir "output\early_heating.json")
if (Test-Path (Join-Path $root "output\early_heating_raw.json")) {
  Copy-Item -Force (Join-Path $root "output\early_heating_raw.json") (Join-Path $appDir "output\early_heating_raw.json")
}
Get-ChildItem (Join-Path $root "output") -Filter "strong_sample_*.csv" | ForEach-Object {
  Copy-Item -Force $_.FullName (Join-Path $appDir "output\$($_.Name)")
}
Get-ChildItem (Join-Path $root "output") -Filter "top20_*.csv" | ForEach-Object {
  Copy-Item -Force $_.FullName (Join-Path $appDir "output\$($_.Name)")
}

if (Test-Path (Join-Path $root "runtime_settings.json")) {
  Copy-Item -Force (Join-Path $root "runtime_settings.json") (Join-Path $appDir "runtime_settings.json")
} elseif (Test-Path (Join-Path $root "runtime_settings.example.json")) {
  Copy-Item -Force (Join-Path $root "runtime_settings.example.json") (Join-Path $appDir "runtime_settings.json")
}

Write-Host "Built: $appDir\StockRanker.exe"

python -m PyInstaller `
  --noconfirm `
  --clean `
  --onefile `
  --name StockRankerOneClick `
  --add-data "templates;templates" `
  --add-data "static;static" `
  stock_ranker_launcher.py

$oneClickExe = Join-Path $root "dist\StockRankerOneClick.exe"
$cnLauncherName = -join ([char[]](21551, 21160, 65, 32929, 31995, 32479, 46, 101, 120, 101))
Copy-Item -LiteralPath $oneClickExe -Destination (Join-Path $root "StockRanker.exe") -Force
Copy-Item -LiteralPath $oneClickExe -Destination (Join-Path $root $cnLauncherName) -Force

Write-Host "Built one-click launcher: $root\StockRanker.exe"
