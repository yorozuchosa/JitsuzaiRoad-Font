# v2 全国実行スクリプト:
# 地方ごとに 01 → 01b → 03 → 04a → 04b → 04c → 05(評価のみ) を 1 つずつ順番に実行し、
# 最後に全国選定（05 --select-only）を行う。
#
# 使い方:
#   powershell -ExecutionPolicy Bypass -File scripts\run_regions.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\run_regions.ps1 -Regions chubu -ForceSteps 01b -SkipDone -NoSelect
#   powershell -ExecutionPolicy Bypass -File scripts\run_regions.ps1 -Regions hokkaido,shikoku -ForceSteps 04b,04c,05 -SkipDone -NoSelect
#   powershell -ExecutionPolicy Bypass -File scripts\run_regions.ps1 -Regions tohoku,kanto,chubu,kansai,chugoku,kyushu -SkipDone
param(
    [string[]]$Regions = @("hokkaido", "tohoku", "kanto", "chubu", "kansai", "chugoku", "shikoku", "kyushu"),
    [int]$Workers = 8,
    [switch]$SkipDone,
    [string[]]$ForceSteps = @(),
    [switch]$NoSelect,
    [string]$RunTag = ""
)
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$Regions = @($Regions | ForEach-Object { "$_".Split(",") } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$ForceSteps = @($ForceSteps | ForEach-Object { "$_".Split(",") } | ForEach-Object { $_.Trim() } | Where-Object { $_ } | ForEach-Object { if ($_ -match '^\d$') { "0$_" } else { "$_" } })

$validRegions = @("hokkaido", "tohoku", "kanto", "chubu", "kansai", "chugoku", "shikoku", "kyushu")
foreach ($vr in $Regions) {
    if ($validRegions -notcontains $vr) { throw "Invalid region name: '$vr'" }
}

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Python venv not found: $py" }

$ts = if ($RunTag) { $RunTag } else { Get-Date -Format "yyyyMMdd-HHmmss" }
$logDir = Join-Path $root "output\candidates\logs\$ts"
New-Item -ItemType Directory -Force $logDir | Out-Null
$summaryLog = Join-Path $logDir "summary.log"

function Write-Note($msg) {
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    $line | Tee-Object -FilePath $summaryLog -Append
}

function Wait-Pbf($r) {
    $f = "data\raw\osm\$r-latest.osm.pbf"
    while ($true) {
        if ((Test-Path $f) -and (Test-Path "$f.md5")) {
            $exp = (Get-Content "$f.md5").Split(" ")[0]
            try { $act = (Get-FileHash $f -Algorithm MD5 -ErrorAction Stop).Hash.ToLower() } catch { $act = "" }
            if ($act -eq $exp) { return }
        }
        Start-Sleep -Seconds 30
    }
}

function Test-StepDone($r, $name) {
    if ($ForceSteps -contains $name) { return $false }
    if (-not $SkipDone) { return $false }
    switch ($name) {
        "01"  { return (Test-Path "data\filtered\roads_$r.parquet") }
        "01b" { return (Test-Path "data\parts\parts_$r.stats.json") -and (Test-Path "data\parts\faces_simple_$r.parquet") }
        "03"  { return (Test-Path "data\tiles\roads_$r\8000m\index.json") -and (Test-Path "data\tiles\roads_$r\junctions.npz") }
        "04a" { return (Test-Path "output\candidates\coarse_04a_$r.parquet") }
        "04b" { return (Test-Path "output\candidates\coarse_04b_$r.parquet") }
        "04c" { return (Test-Path "output\candidates\coarse_04c_$r.parquet") }
        "05"  { return (Test-Path "output\candidates\refined_$r.parquet") }
        default { return $false }
    }
}

function Invoke-Step($r, $name, [string[]]$argv) {
    if (Test-StepDone $r $name) {
        Write-Note ("{0,-8} {1,-6} SKIP (done)" -f $r, $name)
        return
    }
    if ($name -eq "01") { Wait-Pbf $r }
    $log = Join-Path $logDir "${r}_${name}.log"
    Write-Note ("{0,-8} {1,-6} START  log={2}" -f $r, $name, $log)
    $t0 = Get-Date
    # PowerShell 5.1 は外部コマンドの標準エラー（tqdm 等）をエラー扱いするため、この呼び出しだけ Continue にする
    $ErrorActionPreference = "Continue"
    & $py -u @argv *> $log
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    $sec = ((Get-Date) - $t0).TotalSeconds
    if ($code -ne 0) {
        Write-Note ("{0,-8} {1,-6} FAIL   code={2} ({3:N0}s) see {4}" -f $r, $name, $code, $sec, $log)
        throw "$r $name failed with exit code $code (see $log)"
    }
    Write-Note ("{0,-8} {1,-6} DONE   {2:N0}s ({3:N1}m)" -f $r, $name, $sec, ($sec / 60.0))
}

Write-Note ("=== P7 run start: regions=({0}) workers={1} skipDone={2} force=({3}) noSelect={4} ===" -f ($Regions -join ","), $Workers, $SkipDone, ($ForceSteps -join ","), $NoSelect)

foreach ($r in $Regions) {
    Invoke-Step $r "01"  @("src\01_filter_osm.py", "--region", $r)
    Invoke-Step $r "01b" @("src\01b_extract_parts.py", "--region", $r)
    Invoke-Step $r "03"  @("src\03_rasterize_tiles.py", "--region", $r)
    Invoke-Step $r "04a" @("src\04_search_coarse.py", "--region", $r)
    Invoke-Step $r "04b" @("src\04b_search_parts.py", "--region", $r)
    Invoke-Step $r "04c" @("src\04c_search_fun.py", "--region", $r)
    Invoke-Step $r "05"  @("src\05_search_refine.py", "--region", $r, "--no-select", "--workers", "$Workers")
}

if (-not $NoSelect) {
    Invoke-Step "japan" "select" @("src\05_search_refine.py", "--select-only")
}

Write-Note "=== ALL DONE ==="
