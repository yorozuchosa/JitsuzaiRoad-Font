"""JitsuzaiRoad Font v2.0 の配布 ZIP と GitHub リリース用フォルダを作る。

実行:
  python scripts/make_distribution.py

生成物:
  output/font/OFL.txt
  output/font/README.txt
  output/font/JitsuzaiRoad-Font-v2.0.zip
  output/release/distribution/JitsuzaiRoad-Font/  （ZIP 展開＋GitHub 用 README.md）
"""
from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from common import charset, load_config, rpath  # noqa: E402

VERSION = "v2.0"
REPO = "https://github.com/yorozuchosa/JitsuzaiRoad-Font"

SOURCE_FILES = [
    "config.yaml",
    "requirements.txt",
    "docs/DATA_SETUP.md",
    "scripts/download_japan.ps1",
    "scripts/run_regions.ps1",
    "scripts/make_distribution.py",
    "src/common.py",
    "src/topology.py",
    "src/context.py",
    "src/partmatch.py",
    "src/refine_metrics.py",
    "src/refine_pose.py",
    "src/vis.py",
    "src/01_filter_osm.py",
    "src/01b_extract_parts.py",
    "src/02_make_templates.py",
    "src/03_rasterize_tiles.py",
    "src/04_search_coarse.py",
    "src/04b_search_parts.py",
    "src/04c_search_fun.py",
    "src/05_search_refine.py",
    "src/05b_calibrate.py",
    "src/06_export_review.py",
    "src/07_build_font.py",
    "src/hiragana_revenge.py",
    "src/review_template.html",
]


def make_ofl_text(cfg: dict) -> str:
    src = rpath(cfg["font"]["ofl_source"])
    lines = src.read_text(encoding="utf-8").splitlines()
    lines[0] = "Copyright 2026 The JitsuzaiRoad Font Project"
    return "\n".join(lines) + "\n"


def _fmt_place(g: dict) -> str:
    return f"{g.get('prefecture', '')}{g.get('municipality', '')}"


def _osm_url(lat: float, lon: float) -> str:
    return f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=17/{lat:.5f}/{lon:.5f}"


def _pct(g: dict) -> str:
    v = g.get("shape") if g.get("shape") is not None else g.get("f1", 0.0)
    return f"{float(v) * 100:.0f}%"


def build_readme_txt(cfg: dict, v2_glyphs: list[dict], hira_repl: dict[str, dict],
                     v1_glyphs: dict[str, dict], v1_parts: dict) -> str:
    cs = charset(cfg)
    snap = cfg["data"]["osm_snapshot_date"]

    def txt_rows(items: list[tuple[str, dict, str]]) -> str:
        out = []
        for ch, g, tag in items:
            pl = _fmt_place(g)
            t = f"  [{tag}]" if tag else ""
            out.append(f"  {ch}  {pl:<14} {g['lat']:8.5f},{g['lon']:9.5f}  枠{g['frame_m']:5.0f}m  形{_pct(g)}{t}")
        return "\n".join(out)

    v2_by_ch = {g["char"]: g for g in v2_glyphs}
    kata_rows = txt_rows([(c, v2_by_ch[c], "") for c in cs.groups["katakana"] if c in v2_by_ch])
    num_sym_rows = txt_rows([(c, v2_by_ch[c], "") for c in cs.groups["digits"] + cs.groups["symbols"] + cs.groups["marks"]
                             if c in v2_by_ch])
    hira_rows = txt_rows([
        (c, hira_repl[c], "v2再探索") if c in hira_repl else (c, v1_glyphs[c], "v0.1")
        for c in cs.v1_base if c in hira_repl or c in v1_glyphs
    ])

    dak = v1_parts["dakuten"]
    han = v1_parts["handakuten"]

    return f"""JitsuzaiRoad Font（実在道路フォント） {VERSION}
============================================================
日本の実在する道路網（OpenStreetMap）から、ひらがな・カタカナ・数字・記号の形に
見える場所を全国探索し、道路の中心線をそのまま太らせて作ったフォントです。

■ 収録グリフ（210 字 ＋ 半角/全角スペース）
  - ひらがな 82 字（清音 46・小書き 10・濁音 20・半濁音 5・ゔ）
      うち 16 字（おかきそなねのはほみむめやゆよら）と連動する小書き 4 字（ぉゃゅょ）・
      濁音/半濁音 7 字（がぎぞばぱぼぽ）の計 27 グリフを v2.0 で全国再探索・差し替え。
      残り 55 グリフは v0.1 の実在道路グリフをそのまま収録しています。
  - カタカナ 84 字（清音 46・小書き 12・濁音 20・半濁音 5・ヴ）
  - 全角数字 10 字（０〜９）・全角記号 14 字（ー・！？、。「」（）￥％＠＋）・濁点/半濁点 2 字（゛゜）
  - 半角 ASCII 18 字（0-9 ! ? % @ + ( ) ¥。送り幅 0.55 em、% と @ は 0.60 em）

■ ライセンス
  フォント（JitsuzaiRoad-Regular.ttf）: SIL Open Font License 1.1（OFL.txt）
  グリフの元データ（selected_glyphs_v2.json, selected_hiragana_replacements.json,
                    selected_glyphs_v1.json, parts_selected_v1.json）: ODbL 1.0
    https://opendatacommons.org/licenses/odbl/1-0/
  道路データ: Map data © OpenStreetMap contributors
    https://www.openstreetmap.org/copyright
  フォントは OSM データからの Produced Work です。ODbL 4.6 条に従い、元にした派生データ
  （上記 JSON 一式）と、抽出・探索・フォント化のスクリプト一式（source/）を同梱しています。
  地名: 国土交通省 国土数値情報（行政区域データ）を加工して作成
  照合用のお手本: BIZ UDGothic / Zen Maru Gothic（SIL OFL 1.1）。お手本の輪郭はフォントに含みません。

■ データの時点: OpenStreetMap {snap}（Geofabrik 地方別抽出）

■ カタカナ 46 文字の場所（v2.0 全国探索）
{kata_rows}

■ 数字・記号・濁点 26 文字の場所（v2.0 全国探索）
{num_sym_rows}

■ ひらがな 46 文字の場所（v0.1 固定 30 字 ＋ v2.0 再探索 16 字）
{hira_rows}

■ v0.1 固定のひらがな濁音・半濁音に使われているパーツ（v0.1 由来）
  v0.1 濁点 ゛    {_fmt_place(dak):<14} {dak['lat']:8.5f},{dak['lon']:9.5f}
  v0.1 半濁点 ゜  {_fmt_place(han):<14} {han['lat']:8.5f},{han['lon']:9.5f}
  ※ カタカナの濁音/半濁音/ヴ、および v2.0 で差し替えたひらがなの濁音/半濁音（がぎぞばぱぼぽ）、
     単独の ゛・゜・、・。 には、上記 v2.0 探索で採用した地点を使用しています。

■ 合成した文字
  - 小書き（ァ〜ヶ、および差し替えひらがなの ぉゃゅょ）は親字の道路中心線を 0.62 倍に縮小。
  - 濁音・半濁音（カタカナ 26 字・差し替えひらがな 7 字）は親字を 0.88 倍に縮め、v2.0 の ゛・゜ を合成。
  - 半角 ASCII 18 字は全角の道路中心線を縦横同率で縮小し、全角と同じ線幅で輪郭化。
"""


def build_readme_md(cfg: dict, v2_glyphs: list[dict], hira_repl: dict[str, dict],
                    v1_glyphs: dict[str, dict]) -> str:
    cs = charset(cfg)
    snap = cfg["data"]["osm_snapshot_date"]
    v2_by_ch = {g["char"]: g for g in v2_glyphs}

    def md_rows(items: list[tuple[str, dict, str]]) -> str:
        out = []
        for ch, g, tag in items:
            url = _osm_url(g["lat"], g["lon"])
            tcol = f" | {tag}" if tag is not None else ""
            out.append(
                f"| {ch} | {_fmt_place(g)} | [{g['lat']:.5f}, {g['lon']:.5f}]({url}) | "
                f"{g['frame_m']:.0f} m | {_pct(g)}{tcol} |"
            )
        return "\n".join(out)

    kata_md = md_rows([(c, v2_by_ch[c], None) for c in cs.groups["katakana"] if c in v2_by_ch])
    sym_md = md_rows([(c, v2_by_ch[c], None) for c in cs.groups["digits"] + cs.groups["symbols"] + cs.groups["marks"]
                      if c in v2_by_ch])
    hira_md = md_rows([
        (c, hira_repl[c], "v2.0 再探索") if c in hira_repl else (c, v1_glyphs[c], "v0.1")
        for c in cs.v1_base if c in hira_repl or c in v1_glyphs
    ])

    return f"""# 実在道路（JitsuzaiRoad Font {VERSION}）

日本の実在する道路網（OpenStreetMap）から、ひらがな・カタカナ・数字・記号の形と重なる場所を全国探索し、
見つかった道路の中心線をそのまま太らせて文字にした日本語フォントです。

![フォント見本](specimen.png)

![全角・半角混在見本](specimen_mixed.png)

## ダウンロード

**[JitsuzaiRoad-Font-{VERSION}.zip]({REPO}/releases/latest/download/JitsuzaiRoad-Font-{VERSION}.zip)**（[リリースのページ]({REPO}/releases/latest) からも取れます）

- `JitsuzaiRoad-Regular.ttf` をダブルクリックして「インストール」すると、メモ帳やワープロで使えます。
- 収録：**210 文字**（＋半角・全角スペース）
  - ひらがな 82 字（v0.1 固定 55 グリフ ＋ v2.0 全国再探索による差し替え 16 字＋派生 11 字＝27 グリフ）
  - カタカナ 84 字（清音 46・小書き 12・濁音 20・半濁音 5・ヴ）
  - 全角数字 10 字（０〜９）・全角記号 14 字（ー・！？、。「」（）￥％＠＋）・濁点/半濁点 2 字（゛゜）
  - 半角 ASCII 18 字（`0-9 ! ? % @ + ( ) ¥`、送り幅 0.55 em・`%`/`@` は 0.60 em）
- フォント名：「実在道路」（英語名 `JitsuzaiRoad`）

## ライセンス

| もの | ライセンス |
|---|---|
| フォント（`JitsuzaiRoad-Regular.ttf`） | [SIL Open Font License 1.1](OFL.txt)：無料。商用利用・改変・再配布できます（フォント単体の販売は不可） |
| 地点データ（`selected_glyphs_v2.json`・`selected_hiragana_replacements.json`・`selected_glyphs_v1.json`・`parts_selected_v1.json`） | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| プログラム（`source/`） | 地点データの作り方を示すために同梱しています |

- 道路データ：Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
- フォントは OSM のデータから作った Produced Work です。ODbL 4.6 条に従い、元にした地点データと、抽出・探索・フォント化のプログラムを同梱しています。
- 地名：国土交通省 国土数値情報（行政区域データ）を加工して作成
- 形を照合するお手本に BIZ UDGothic / Zen Maru Gothic（SIL OFL 1.1）を使いました。お手本の輪郭はフォントに含みません。
- データの時点：OpenStreetMap {snap}

## カタカナ 46 文字の場所（v2.0）

座標をクリックすると OpenStreetMap の地図が開きます。

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 |
|---|---|---|---|---|
{kata_md}

## 数字・記号・濁点 26 文字の場所（v2.0）

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 |
|---|---|---|---|---|
{sym_md}

## ひらがな 46 文字の場所（v0.1 固定 30 字 ＋ v2.0 再探索 16 字）

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 | 由来 |
|---|---|---|---|---|---|
{hira_md}

合成した文字（小書き・濁音・半濁音・ASCII 半角）や v0.1 固定濁点パーツの詳細は [README.txt](README.txt) にあります。

## 作り方を再現する

`source/` に、道路データの抽出から全国探索・較正・フォント化までのプログラム一式があります。
道路データの用意は [source/docs/DATA_SETUP.md](source/docs/DATA_SETUP.md) を見てください。

```powershell
pip install -r source/requirements.txt
powershell -ExecutionPolicy Bypass -File source/scripts/run_regions.ps1
python source/src/06_export_review.py --photos 24
python source/src/07_build_font.py
```

---

## English

**JitsuzaiRoad ({VERSION})** ("real roads") is a free Japanese font (hiragana, katakana, digits, symbols, and halfwidth ASCII — 210 glyphs) traced from real road networks in Japan found in OpenStreetMap.
Each glyph was discovered by searching Japan's road network for places whose road centerlines match the character shape, then thickened to a uniform stroke width.

- Font: SIL Open Font License 1.1 / Glyph location data: ODbL 1.0
- Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)
- The font is a Produced Work of OSM data. As required by ODbL section 4.6, the derived location data and the scripts used to make it are included.
"""


def main():
    cfg = load_config()
    font_dir = rpath(cfg["font"]["out_dir"])
    ttf = font_dir / f"{cfg['font']['family']}-Regular.ttf"
    spec = font_dir / "specimen.png"
    spec_mix = font_dir / "specimen_mixed.png"
    for p in (ttf, spec, spec_mix):
        if not p.exists():
            raise SystemExit(f"必要なファイルがありません: {p}（先に 07_build_font.py を実行してください）")

    v2_path = rpath(cfg["review"]["selected_out"])
    hira_repl_path = rpath("output/selected_hiragana_replacements.json")
    v1_sel_path = rpath(cfg["search_refine"]["selection"]["v1_selected"])
    v1_parts_path = rpath(cfg["search_refine"]["selection"]["v1_parts"])

    v2_glyphs = json.loads(v2_path.read_text(encoding="utf-8"))["glyphs"]
    hira_repl_list = json.loads(hira_repl_path.read_text(encoding="utf-8"))["glyphs"] if hira_repl_path.exists() else []
    hira_repl = {g["char"]: g for g in hira_repl_list}
    v1_glyphs = {g["char"]: g for g in json.loads(v1_sel_path.read_text(encoding="utf-8"))["glyphs"]}
    v1_parts = json.loads(v1_parts_path.read_text(encoding="utf-8"))["parts"]

    ofl_path = font_dir / "OFL.txt"
    ofl_path.write_text(make_ofl_text(cfg), encoding="utf-8")

    readme_txt_path = font_dir / "README.txt"
    readme_txt_path.write_text(build_readme_txt(cfg, v2_glyphs, hira_repl, v1_glyphs, v1_parts), encoding="utf-8")

    zip_path = font_dir / f"{cfg['font']['family']}-Font-{VERSION}.zip"
    top_files = [
        (ttf, ttf.name),
        (ofl_path, "OFL.txt"),
        (readme_txt_path, "README.txt"),
        (spec, "specimen.png"),
        (spec_mix, "specimen_mixed.png"),
        (v2_path, "selected_glyphs_v2.json"),
        (hira_repl_path, "selected_hiragana_replacements.json"),
        (v1_sel_path, "selected_glyphs_v1.json"),
        (v1_parts_path, "parts_selected_v1.json"),
    ]
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for src, arc in top_files:
            if src.exists():
                z.write(src, arc)
        for rel_p in SOURCE_FILES:
            p = ROOT / rel_p
            if p.exists():
                z.write(p, f"source/{rel_p}")
    print(f"wrote {zip_path} ({zip_path.stat().st_size / 1024:.1f} KB)")

    out_dir = ROOT / "output/release/distribution/JitsuzaiRoad-Font"
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in out_dir.iterdir():
        if p.name == ".git":
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(out_dir)

    (out_dir / "README.md").write_text(build_readme_md(cfg, v2_glyphs, hira_repl, v1_glyphs), encoding="utf-8")
    for p in sorted(out_dir.rglob("*")):
        if p.is_file() and ".git" not in p.parts:
            print(f"{p.stat().st_size:9d}  {p.relative_to(out_dir).as_posix()}")
    print("ok", out_dir)


if __name__ == "__main__":
    main()
