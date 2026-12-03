# 地方ごとに 01 → 03 → 04 → 05(評価のみ) を順に実行し、最後に全国選定（05 --select-only）を行う。
# pbf が未ダウンロード／ダウンロード中の地方は、MD5 が一致するまで待つ。
# 使い方: powershell -ExecutionPolicy Bypass -File scripts\run_regions.ps1 [-Regions tohoku,kanto] [-SkipDone]
param(
    [string[]]$Regions = @("tohoku", "kanto", "chubu", "kansai", "chugoku", "shikoku", "kyushu"),
    [switch]$SkipDone
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$logDir = Join-Path $root "output\candidates\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null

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

function Invoke-Step($r, $name, [string[]]$argv) {
    $log = Join-Path $logDir "$r`_$name.log"
    $t0 = Get-Date
    # PowerShell 5.1 は外部コマンドの標準エラー（tqdm の進捗表示）をエラー扱いするので、この呼び出しだけ Continue にする
    $ErrorActionPreference = "Continue"
    & $py -u @argv *> $log
    $ErrorActionPreference = "Stop"
    if ($LASTEXITCODE -ne 0) { throw "$r $name failed (see $log)" }
    "{0} {1,-8} {2,-6} {3:N0}s" -f (Get-Date -Format "HH:mm:ss"), $r, $name, ((Get-Date) - $t0).TotalSeconds
}

foreach ($r in $Regions) {
    if ($SkipDone -and (Test-Path "output\candidates\refined_$r.parquet")) { "$r : skip (done)"; continue }
    Wait-Pbf $r
    Invoke-Step $r "01" @("src\01_filter_osm.py", "--region", $r)
    Invoke-Step $r "03" @("src\03_rasterize_tiles.py", "--region", $r)
    Invoke-Step $r "04" @("src\04_search_coarse.py", "--region", $r)
    Invoke-Step $r "05" @("src\05_search_refine.py", "--region", $r, "--no-select")
}
Invoke-Step "japan" "select" @("src\05_search_refine.py", "--select-only")
"ALL DONE"
