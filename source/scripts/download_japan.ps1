# 全国展開用データの取得（地方別 OSM pbf ＋ 国土数値情報 N03 全国版）
# 使い方: powershell -ExecutionPolicy Bypass -File scripts\download_japan.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$osm = Join-Path $root "data\raw\osm"
$adm = Join-Path $root "data\raw\admin"

$regions = "tohoku", "kanto", "chubu", "kansai", "chugoku", "shikoku", "kyushu"
foreach ($r in $regions) {
    $f = Join-Path $osm "$r-latest.osm.pbf"
    $url = "https://download.geofabrik.de/asia/japan/$r-latest.osm.pbf"
    curl.exe -sSL -f -o "$f.md5" "$url.md5"
    $expected = (Get-Content "$f.md5").Split(" ")[0]
    if ((Test-Path $f) -and ((Get-FileHash $f -Algorithm MD5).Hash.ToLower() -eq $expected)) {
        Write-Output "$r : already OK"
        continue
    }
    curl.exe -sSL -f -o $f $url
    $actual = (Get-FileHash $f -Algorithm MD5).Hash.ToLower()
    if ($actual -ne $expected) { throw "$r : MD5 mismatch ($actual != $expected)" }
    Write-Output ("{0} : OK {1:N0} MB" -f $r, ((Get-Item $f).Length / 1MB))
}

$zip = Join-Path $adm "N03-20260101_GML.zip"
if (-not (Test-Path (Join-Path $adm "N03-20260101\N03-20260101.geojson"))) {
    curl.exe -sSL -f -o $zip "https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2026/N03-20260101_GML.zip"
    Expand-Archive $zip -DestinationPath (Join-Path $adm "N03-20260101") -Force
}
Get-ChildItem (Join-Path $adm "N03-20260101") -Recurse -Filter *.geojson | ForEach-Object { "N03: {0} {1:N0} MB" -f $_.Name, ($_.Length / 1MB) }
Write-Output "DONE"
