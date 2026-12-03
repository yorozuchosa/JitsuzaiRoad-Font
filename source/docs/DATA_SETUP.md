# Phase 0: 環境構築とデータ入手

## 0. Python 環境（Windows / PowerShell）
既定の `python` は 3.15 で、`geopandas` / `pyosmium` / `torch` のホイールがまだ無い可能性が高いため、**3.12 の venv** を使う。

```powershell
cd E:\YouTube制作\road-font-project
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -r requirements.txt
# GPU 探索を使う場合（RTX 4070 / CUDA 12.x 版 torch）
pip install torch --index-url https://download.pytorch.org/whl/cu124
```

`osmium` は Windows では CLI（osmium-tool）が入れにくいので、**pyosmium（pip の `osmium` パッケージ）だけで完結**させる。
`ffmpeg` は既に WinGet 版が PATH にある（Phase 4 で使用）。

---

## 1. 道路データ（OpenStreetMap / Geofabrik）

| 用途 | ファイル | URL | 配置先 |
|---|---|---|---|
| MVP | `hokkaido-latest.osm.pbf`（数百MB） | https://download.geofabrik.de/asia/japan/hokkaido-latest.osm.pbf | `data/raw/osm/` |
| 本番 | `japan-latest.osm.pbf`（約2GB） | https://download.geofabrik.de/asia/japan-latest.osm.pbf | `data/raw/osm/` |

- 同じ場所にある `.md5` も取得して整合性を確認する。
- ダウンロード日（= データ断面）を `config.yaml` の `data.osm_snapshot_date` に記録する（動画の概要欄にも記載）。
- 本番では `japan-latest` 1本より、地方別 pbf（hokkaido, tohoku, kanto, …）を並べる方がメモリ・再実行の面で扱いやすい。

```powershell
Invoke-WebRequest https://download.geofabrik.de/asia/japan/hokkaido-latest.osm.pbf -OutFile data\raw\osm\hokkaido-latest.osm.pbf
Invoke-WebRequest https://download.geofabrik.de/asia/japan/hokkaido-latest.osm.pbf.md5 -OutFile data\raw\osm\hokkaido-latest.osm.pbf.md5
(Get-FileHash data\raw\osm\hokkaido-latest.osm.pbf -Algorithm MD5).Hash
```

## 2. 行政区域データ（国土数値情報 N03）

**取得済み（MVP）:** 2026年版 北海道 `N03-20260101_01_GML.zip` → `data/raw/admin/N03-20260101_01/`
直リンク: `https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2026/N03-20260101_01_GML.zip`（全国は `N03-20260101_GML.zip`, 約766MB）

1. https://nlftp.mlit.go.jp/ksj/ → 「2. 政策区域」→「行政区域」（データ番号 N03）を開く
2. **最新年度**の「北海道」（MVP）と「全国」（本番）の zip をダウンロード
3. 展開した中の `N03-*.geojson`（無ければ `.shp` 一式）を `data/raw/admin/` に置く
4. ファイル名を `config.yaml` の `data.admin_boundaries` に書く

属性 `N03_001`=都道府県、`N03_004`=市区町村名（政令市は `N03_003` も併用）。`05_search_refine.py` で候補中心点との空間結合に使う（外部 API 不使用）。

## 3. 基準フォント（テンプレート生成専用）

道路は「線」なので、**線幅が均一なゴシック／丸ゴシック**が一致しやすい。明朝はトメ・ハライの太さ変化があり不向き。

| 優先 | フォント | 入手先 | ライセンス |
|---|---|---|---|
| 主 | BIZ UDGothic Regular | https://fonts.google.com/specimen/BIZ+UDGothic | SIL OFL 1.1 |
| 副 | Zen Maru Gothic Regular | https://fonts.google.com/specimen/Zen+Maru+Gothic | SIL OFL 1.1 |
| 副 | Noto Sans JP | https://fonts.google.com/noto/specimen/Noto+Sans+JP | SIL OFL 1.1 |

- `.ttf` を `data/raw/fonts/` に置き、`config.yaml` の `templates.fonts` に列挙する（複数書くとフォント違いのテンプレートも探索する）。
- フォントは「お手本の形」として使うだけで、完成フォントに輪郭は含めない。

## 4. 航空写真（国土地理院タイル）※Phase 1 では取得しない
- Phase 2 以降、採用候補の周辺だけを取得し `data/gsi_cache/` にキャッシュ。リクエスト間隔は `config.yaml` の `gsi.request_interval_sec` を守る。

---

## 5. YouTube 投稿（収益化）を見据えた出典・利用条件メモ
動画は 8 分超・収益化前提なので、**最初から出典表記を素材に入れる設計**にする。

| データ | 条件（要点） | 動画・概要欄での表記例 |
|---|---|---|
| OpenStreetMap | ODbL。地図画像・動画・フォントは「Produced Work」扱いで商用可、帰属表示必須。ODbL 4.6 条により元データ（採用地点リスト等）を ODbL で提供 | 画面：`Map data © OpenStreetMap contributors`／概要欄・エンドクレジット：`https://www.openstreetmap.org/copyright` |
| 国土数値情報 N03 | 2026年版は「オープンデータ（CC BY 4.0）」。商用可・出典明示・加工した旨の明記が必要 | `出典：国土交通省 国土数値情報（行政区域データ）を加工して作成` |
| 地理院タイル（空中写真） | 国土地理院コンテンツ利用規約に従い商用可。出典＋加工した旨が必須。基本測量成果（電子国土基本図オルソ画像）が混在するため、地点確定後に地理院へ申請不要か確認する | `出典：国土地理院（地理院タイル「全国最新写真（シームレス）」を加工して作成）` |
| 基準フォント | OFL。テンプレート生成にのみ使用し、配布物に含めない | 表記任意（クレジットに入れると丁寧） |

- 完成フォント `JitsuzaiRoad-Regular.ttf` は OSM から作った成果物なので、フォントの配布時も `© OpenStreetMap contributors` を同梱の README / name テーブルに入れる。
- 各規約は改定されることがあるため、**投稿前に一度だけ最新版を確認**する。
