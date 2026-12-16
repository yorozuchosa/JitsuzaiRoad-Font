# 実在道路（JitsuzaiRoad Font v3.0「コーディング＋顔文字編」）

日本の実在する道路網（OpenStreetMap）から、字の形と重なる場所を全国探索し、
見つかった道路の中心線をそのまま太らせて文字にしたフォントです。v3.0 では、英字・記号に加え、プログラムを書くための**等幅版（Mono）**と、**顔文字・欧文アクセント**の字を収録しました。

![通常版の見本](specimen_v3.png)

![Mono 版の見本](specimen_mono.png)

## ダウンロード

**[JitsuzaiRoad-Font-v3.0.zip](https://github.com/yorozuchosa/JitsuzaiRoad-Font/releases/latest/download/JitsuzaiRoad-Font-v3.0.zip)**（[リリースのページ](https://github.com/yorozuchosa/JitsuzaiRoad-Font/releases/latest) からも取れます）

| ファイル | フォント名 | 中身 |
|---|---|---|
| `JitsuzaiRoad-v3-Regular.ttf` | JitsuzaiRoad v3 | 通常版。646 字（漢字なし） |
| `JitsuzaiRoadMono-Regular.ttf` | JitsuzaiRoad Mono | 等幅版。半角 0.55 em・全角 1.1 em、0 は斜線入り |

- .ttf をダブルクリックして「インストール」すると使えます。
- VS Code で使うには、設定に `"editor.fontFamily": "JitsuzaiRoad Mono"` と書きます。
- 通常版で斜線入りの 0 を使うには、OpenType の機能 `zero`（または `ss01`）を入れてください。

## 収録している字（合計 646 字・漢字は含みません）

- **かな・英数字・記号**：ひらがな・カタカナ・ASCII・全角英数記号（381 字）
- **全国探索した 42 字**：アクセント記号 `´ ¨ ˇ ˘ ¸ ˙ ˚`、ギリシャ・キリル・数学 `ε φ ω Д д з ∀ ∇ ∩ ⊂ ⊃ °`、顔文字の部品 `□ △ ▽ ヽ ┐ ┌ ╯ ︵ ┻ ━ ╬ ʕ ʔ ᴥ ง`、取り直し `i j ; # I [ '` と斜線入り `0`（さらに `G ÷ | B M Q Z "` もクリーン化）
- **流用・合成**：アクセント付きの英字 149 字（`À É ñ ü č ŝ` など）、結合記号 11 字、半角カナ 63 字、`ˆ ˜ ¯ •`、`ヾ`、`ı ȷ`、`彡`。半角 `?` に点を付けました
- 代表的な顔文字 20 種（`(´・ω・｀)`・`(╯°□°）╯︵ ┻━┻`・`ʕ•ᴥ•ʔ` など）がすべて打てます
- 収録していない字：漢字、および `Æ Ø ß Œ Ł` など合成で作れない欧文 40 字

## ライセンス

| もの | ライセンス |
|---|---|
| フォント（`*.ttf`） | [SIL Open Font License 1.1](OFL.txt)：無料。商用利用・改変・再配布できます（フォント単体の販売は不可） |
| 地点データ（`data/*.json`） | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| プログラム（`source/`） | 地点データの作り方を示すために同梱しています |

- 道路データ：Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
- フォントは OSM のデータから作った Produced Work です。ODbL 4.6 条に従い、元にした地点データと、v3.0 の抽出・探索・フォント化のプログラムを配布 ZIP に同梱しています（v0.1・v2.0 のプログラムは各版の配布にあります）。
- 地名：国土交通省 国土数値情報（行政区域データ）を加工して作成
- 形を照合するお手本に BIZ UDGothic・Zen Maru Gothic・Noto Sans・Noto Sans JP・Noto Sans Thai（SIL OFL 1.1）を使いました。お手本の輪郭はフォントに含みません。
- データの時点：OpenStreetMap 2026-12-03

## v3.0 で追加探索した 42 字の場所

座標をクリックすると OpenStreetMap の地図が開きます。

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 | メモ |
|---|---|---|---|---|---|
| i | 新潟県新潟市 | [37.77727, 138.89944](https://www.openstreetmap.org/?mlat=37.77727&mlon=138.89944#map=17/37.77727/138.89944) | 245 m | 98% |  |
| j | 千葉県夷隅郡大多喜町 | [35.31622, 140.24730](https://www.openstreetmap.org/?mlat=35.31622&mlon=140.24730#map=17/35.31622/140.24730) | 473 m | 61% |  |
| ; | 岩手県花巻市 | [39.31860, 141.20574](https://www.openstreetmap.org/?mlat=39.31860&mlon=141.20574#map=17/39.31860/141.20574) | 852 m | 70% |  |
| # | 兵庫県加古郡播磨町 | [34.71013, 134.85216](https://www.openstreetmap.org/?mlat=34.71013&mlon=134.85216#map=17/34.71013/134.85216) | 450 m | 87% |  |
| I | 石川県かほく市 | [36.70570, 136.70868](https://www.openstreetmap.org/?mlat=36.70570&mlon=136.70868#map=17/36.70570/136.70868) | 200 m | 96% |  |
| [ | 岡山県倉敷市 | [34.52925, 133.71236](https://www.openstreetmap.org/?mlat=34.52925&mlon=133.71236#map=17/34.52925/133.71236) | 210 m | 95% |  |
| ' | 北海道広尾郡大樹町 | [42.46415, 143.17364](https://www.openstreetmap.org/?mlat=42.46415&mlon=143.17364#map=17/42.46415/143.17364) | 871 m | 100% |  |
| ´ | 北海道紋別郡遠軽町 | [44.04970, 143.38983](https://www.openstreetmap.org/?mlat=44.04970&mlon=143.38983#map=17/44.04970/143.38983) | 745 m | 95% |  |
| ¨ | 兵庫県神戸市 | [34.69000, 135.26912](https://www.openstreetmap.org/?mlat=34.69000&mlon=135.26912#map=17/34.69000/135.26912) | 203 m | 82% |  |
| ˇ | 愛知県岡崎市 | [34.94566, 137.40964](https://www.openstreetmap.org/?mlat=34.94566&mlon=137.40964#map=17/34.94566/137.40964) | 400 m | 97% |  |
| ˘ | 愛媛県大洲市 | [33.58544, 132.46319](https://www.openstreetmap.org/?mlat=33.58544&mlon=132.46319#map=17/33.58544/132.46319) | 288 m | 96% |  |
| ¸ | 山口県萩市 | [34.39987, 131.50421](https://www.openstreetmap.org/?mlat=34.39987&mlon=131.50421#map=17/34.39987/131.50421) | 190 m | 95% |  |
| ˙ | 東京都小笠原村 | [24.79839, 141.31799](https://www.openstreetmap.org/?mlat=24.79839&mlon=141.31799#map=17/24.79839/141.31799) | 294 m | 91% |  |
| ˚ | 茨城県結城郡八千代町 | [36.23219, 139.90081](https://www.openstreetmap.org/?mlat=36.23219&mlon=139.90081#map=17/36.23219/139.90081) | 258 m | 90% |  |
| ω | 大分県豊後大野市 | [32.95236, 131.48407](https://www.openstreetmap.org/?mlat=32.95236&mlon=131.48407#map=17/32.95236/131.48407) | 190 m | 83% |  |
| ∀ | 北海道余市郡仁木町 | [43.14214, 140.74334](https://www.openstreetmap.org/?mlat=43.14214&mlon=140.74334#map=17/43.14214/140.74334) | 180 m | 96% |  |
| ε | 熊本県球磨郡球磨村 | [32.22373, 130.66156](https://www.openstreetmap.org/?mlat=32.22373&mlon=130.66156#map=17/32.22373/130.66156) | 425 m | 87% | з の道を 180.0° 回したもの |
| φ | 兵庫県養父市 | [35.38960, 134.62642](https://www.openstreetmap.org/?mlat=35.38960&mlon=134.62642#map=17/35.38960/134.62642) | 304 m | 73% |  |
| ° | 山口県岩国市 | [34.14621, 132.03536](https://www.openstreetmap.org/?mlat=34.14621&mlon=132.03536#map=17/34.14621/132.03536) | 205 m | 98% |  |
| ⊂ | 岩手県盛岡市 | [39.66375, 141.32822](https://www.openstreetmap.org/?mlat=39.66375&mlon=141.32822#map=17/39.66375/141.32822) | 320 m | 98% |  |
| ⊃ | 北海道枝幸郡中頓別町 | [44.87012, 142.37409](https://www.openstreetmap.org/?mlat=44.87012&mlon=142.37409#map=17/44.87012/142.37409) | 190 m | 97% |  |
| ∩ | 北海道川上郡弟子屈町 | [43.62667, 144.24844](https://www.openstreetmap.org/?mlat=43.62667&mlon=144.24844#map=17/43.62667/144.24844) | 210 m | 98% |  |
| ∇ | 福島県須賀川市 | [37.27985, 140.35719](https://www.openstreetmap.org/?mlat=37.27985&mlon=140.35719#map=17/37.27985/140.35719) | 199 m | 97% |  |
| Д | 兵庫県洲本市 | [34.39308, 134.80751](https://www.openstreetmap.org/?mlat=34.39308&mlon=134.80751#map=17/34.39308/134.80751) | 190 m | 89% |  |
| д | 新潟県南魚沼市 | [37.03085, 138.86352](https://www.openstreetmap.org/?mlat=37.03085&mlon=138.86352#map=17/37.03085/138.86352) | 200 m | 93% |  |
| з | 熊本県球磨郡球磨村 | [32.22373, 130.66156](https://www.openstreetmap.org/?mlat=32.22373&mlon=130.66156#map=17/32.22373/130.66156) | 425 m | 87% |  |
| ▽ | 鹿児島県曽於市 | [31.65377, 131.03329](https://www.openstreetmap.org/?mlat=31.65377&mlon=131.03329#map=17/31.65377/131.03329) | 274 m | 95% |  |
| △ | 茨城県筑西市 | [36.25107, 139.95642](https://www.openstreetmap.org/?mlat=36.25107&mlon=139.95642#map=17/36.25107/139.95642) | 215 m | 96% |  |
| □ | 山口県宇部市 | [33.93785, 131.24525](https://www.openstreetmap.org/?mlat=33.93785&mlon=131.24525#map=17/33.93785/131.24525) | 320 m | 95% |  |
| ヽ | 秋田県大館市 | [40.10945, 140.67174](https://www.openstreetmap.org/?mlat=40.10945&mlon=140.67174#map=17/40.10945/140.67174) | 478 m | 99% |  |
| ┐ | 奈良県御所市 | [34.44094, 135.72413](https://www.openstreetmap.org/?mlat=34.44094&mlon=135.72413#map=17/34.44094/135.72413) | 336 m | 98% |  |
| ┌ | 新潟県上越市 | [37.07763, 138.27032](https://www.openstreetmap.org/?mlat=37.07763&mlon=138.27032#map=17/37.07763/138.27032) | 400 m | 97% |  |
| ╯ | 長崎県諫早市 | [32.82401, 130.01028](https://www.openstreetmap.org/?mlat=32.82401&mlon=130.01028#map=17/32.82401/130.01028) | 220 m | 97% |  |
| ︵ | 和歌山県日高郡由良町 | [33.99259, 135.09354](https://www.openstreetmap.org/?mlat=33.99259&mlon=135.09354#map=17/33.99259/135.09354) | 320 m | 100% |  |
| ┻ | 北海道野付郡別海町 | [43.43507, 144.94495](https://www.openstreetmap.org/?mlat=43.43507&mlon=144.94495#map=17/43.43507/144.94495) | 1046 m | 96% |  |
| ━ | 北海道苫小牧市 | [42.71869, 141.48852](https://www.openstreetmap.org/?mlat=42.71869&mlon=141.48852#map=17/42.71869/141.48852) | 6868 m | 96% |  |
| ╬ | 宮城県岩沼市 | [38.09981, 140.91663](https://www.openstreetmap.org/?mlat=38.09981&mlon=140.91663#map=17/38.09981/140.91663) | 336 m | 93% |  |
| ʕ | 青森県上北郡野辺地町 | [40.85462, 141.04707](https://www.openstreetmap.org/?mlat=40.85462&mlon=141.04707#map=17/40.85462/141.04707) | 170 m | 91% |  |
| ʔ | 兵庫県丹波篠山市 | [35.07629, 135.14059](https://www.openstreetmap.org/?mlat=35.07629&mlon=135.14059#map=17/35.07629/135.14059) | 200 m | 99% |  |
| ᴥ | 広島県広島市 | [34.48810, 132.45570](https://www.openstreetmap.org/?mlat=34.48810&mlon=132.45570#map=17/34.48810/132.45570) | 190 m | 79% |  |
| ง | 岐阜県各務原市 | [35.37562, 136.83021](https://www.openstreetmap.org/?mlat=35.37562&mlon=136.83021#map=17/35.37562/136.83021) | 320 m | 83% |  |
| 0̸ | 栃木県那須塩原市 | [36.92421, 139.96722](https://www.openstreetmap.org/?mlat=36.92421&mlon=139.96722#map=17/36.92421/139.96722) | 190 m | 84% | 斜線入り 0（Mono 版の 0、通常版は機能 zero・ss01） |

それ以外の字の場所は `data/` の JSON（英字記号・v2.0・v0.1）にあります。

---

## English

**JitsuzaiRoad v3.0 "Coding + Kaomoji"** ("real roads") is a free font traced from real road networks in Japan found in OpenStreetMap.
v3.0 adds ASCII letters & symbols, a monospaced edition (**JitsuzaiRoad Mono**, 0.55 em / 1.1 em, slashed zero) for code editors, kaomoji parts (`ω Д ∀ ╯ ┻━┻ ʕ ᴥ ʔ` …), and 149 accented Latin letters built from road-traced marks (646 glyphs, kanji not included).

- Font: SIL Open Font License 1.1 / Glyph location data: ODbL 1.0
- Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)
- The font is a Produced Work of OSM data. As required by ODbL section 4.6, the derived location data and the scripts used to make it are included.
