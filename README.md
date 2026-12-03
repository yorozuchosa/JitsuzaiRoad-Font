# 実在道路（JitsuzaiRoad Font）

日本の実在する道路から作った、ひらがなのフォントです。
全国およそ 721 万本の道路データ（OpenStreetMap）から、ひらがなの形とぴったり重なる場所をプログラムで探し、
見つかった道路の中心線をそのまま太らせて文字にしました。

![フォント見本](specimen.png)

## ダウンロード

**[JitsuzaiRoad-Font-v0.1.zip](https://github.com/yorozuchosa/JitsuzaiRoad-Font/releases/latest/download/JitsuzaiRoad-Font-v0.1.zip)**（[リリースのページ](https://github.com/yorozuchosa/JitsuzaiRoad-Font/releases/latest) からも取れます）

- `JitsuzaiRoad-Regular.ttf` をダブルクリックして「インストール」すると、メモ帳やワープロで使えます。
- 収録：ひらがな 46 文字、小書き（ぁぃぅぇぉっゃゅょゎ）、濁音・半濁音、句読点（、。）など 86 文字。
- フォント名：「実在道路」（英語名 JitsuzaiRoad）

## ライセンス

| もの | ライセンス |
|---|---|
| フォント（`JitsuzaiRoad-Regular.ttf`） | [SIL Open Font License 1.1](OFL.txt)：無料。商用利用・改変・再配布できます（フォント単体の販売は不可） |
| 地点データ（`selected_glyphs.json`・`parts_selected.json`） | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| プログラム（`source/`） | 地点データの作り方を示すために同梱しています |

- 道路データ：Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
- フォントは OSM のデータから作った Produced Work です。ODbL 4.6 条に従い、元にした地点データと、抽出・探索・フォント化のプログラムを同梱しています。
- 地名：国土交通省 国土数値情報（行政区域データ）を加工して作成
- 形を照合するお手本に BIZ UDGothic / Zen Maru Gothic（SIL OFL 1.1）を使いました。お手本の輪郭はフォントに含みません。
- データの時点：OpenStreetMap 2026-12-03

## 46 文字の場所

一致度は、文字の中心線と道路がどれだけ重なっているか。座標をクリックすると OpenStreetMap の地図が開きます。

| 字 | 場所 | 座標 | 枠の大きさ | 一致度 |
|---|---|---|---|---|
| あ | 千葉県香取市 | [35.79268, 140.60792](https://www.openstreetmap.org/?mlat=35.79268&mlon=140.60792#map=17/35.79268/140.60792) | 304 m | 76% |
| い | 秋田県南秋田郡大潟村 | [39.99007, 140.06387](https://www.openstreetmap.org/?mlat=39.99007&mlon=140.06387#map=17/39.99007/140.06387) | 500 m | 83% |
| う | 大分県玖珠郡九重町 | [33.26040, 131.28209](https://www.openstreetmap.org/?mlat=33.26040&mlon=131.28209#map=17/33.26040/131.28209) | 800 m | 87% |
| え | 広島県三次市 | [34.69364, 132.91712](https://www.openstreetmap.org/?mlat=34.69364&mlon=132.91712#map=17/34.69364/132.91712) | 375 m | 77% |
| お | 北海道稚内市 | [45.51723, 141.92277](https://www.openstreetmap.org/?mlat=45.51723&mlon=141.92277#map=17/45.51723/141.92277) | 190 m | 74% |
| か | 静岡県浜松市 | [34.69246, 137.65104](https://www.openstreetmap.org/?mlat=34.69246&mlon=137.65104#map=17/34.69246/137.65104) | 272 m | 79% |
| き | 福井県三方郡美浜町 | [35.70639, 135.97186](https://www.openstreetmap.org/?mlat=35.70639&mlon=135.97186#map=17/35.70639/135.97186) | 600 m | 79% |
| く | 北海道宗谷郡猿払村 | [45.21908, 142.09543](https://www.openstreetmap.org/?mlat=45.21908&mlon=142.09543#map=17/45.21908/142.09543) | 200 m | 97% |
| け | 富山県砺波市 | [36.64418, 136.92016](https://www.openstreetmap.org/?mlat=36.64418&mlon=136.92016#map=17/36.64418/136.92016) | 210 m | 85% |
| こ | 千葉県木更津市 | [35.33236, 140.02761](https://www.openstreetmap.org/?mlat=35.33236&mlon=140.02761#map=17/35.33236/140.02761) | 500 m | 87% |
| さ | 和歌山県新宮市 | [33.76227, 135.80662](https://www.openstreetmap.org/?mlat=33.76227&mlon=135.80662#map=17/33.76227/135.80662) | 475 m | 79% |
| し | 神奈川県愛甲郡清川村 | [35.51247, 139.25886](https://www.openstreetmap.org/?mlat=35.51247&mlon=139.25886#map=17/35.51247/139.25886) | 210 m | 95% |
| す | 宮城県石巻市 | [38.51804, 141.34208](https://www.openstreetmap.org/?mlat=38.51804&mlon=141.34208#map=17/38.51804/141.34208) | 200 m | 86% |
| せ | 新潟県長岡市 | [37.42276, 138.83923](https://www.openstreetmap.org/?mlat=37.42276&mlon=138.83923#map=17/37.42276/138.83923) | 220 m | 86% |
| そ | 長野県千曲市 | [36.51927, 138.05676](https://www.openstreetmap.org/?mlat=36.51927&mlon=138.05676#map=17/36.51927/138.05676) | 288 m | 81% |
| た | 島根県松江市 | [35.45105, 133.13051](https://www.openstreetmap.org/?mlat=35.45105&mlon=133.13051#map=17/35.45105/133.13051) | 190 m | 79% |
| ち | 宮城県加美郡加美町 | [38.68385, 140.68043](https://www.openstreetmap.org/?mlat=38.68385&mlon=140.68043#map=17/38.68385/140.68043) | 336 m | 83% |
| つ | 広島県福山市 | [34.37224, 133.35812](https://www.openstreetmap.org/?mlat=34.37224&mlon=133.35812#map=17/34.37224/133.35812) | 190 m | 95% |
| て | 大分県玖珠郡九重町 | [33.20151, 131.21592](https://www.openstreetmap.org/?mlat=33.20151&mlon=131.21592#map=17/33.20151/131.21592) | 220 m | 89% |
| と | 和歌山県田辺市 | [33.84908, 135.58115](https://www.openstreetmap.org/?mlat=33.84908&mlon=135.58115#map=17/33.84908/135.58115) | 550 m | 88% |
| な | 千葉県鴨川市 | [35.14083, 139.99595](https://www.openstreetmap.org/?mlat=35.14083&mlon=139.99595#map=17/35.14083/139.99595) | 210 m | 71% |
| に | 秋田県南秋田郡大潟村 | [40.00622, 139.96627](https://www.openstreetmap.org/?mlat=40.00622&mlon=139.96627#map=17/40.00622/139.96627) | 200 m | 83% |
| ぬ | 新潟県三条市 | [37.52855, 139.06199](https://www.openstreetmap.org/?mlat=37.52855&mlon=139.06199#map=17/37.52855/139.06199) | 1312 m | 72% |
| ね | 福岡県朝倉郡筑前町 | [33.47687, 130.58492](https://www.openstreetmap.org/?mlat=33.47687&mlon=130.58492#map=17/33.47687/130.58492) | 200 m | 78% |
| の | 佐賀県神埼市 | [33.39323, 130.32160](https://www.openstreetmap.org/?mlat=33.39323&mlon=130.32160#map=17/33.39323/130.32160) | 190 m | 78% |
| は | 大阪府泉大津市 | [34.50235, 135.40719](https://www.openstreetmap.org/?mlat=34.50235&mlon=135.40719#map=17/34.50235/135.40719) | 200 m | 85% |
| ひ | 千葉県南房総市 | [35.07550, 139.83172](https://www.openstreetmap.org/?mlat=35.07550&mlon=139.83172#map=17/35.07550/139.83172) | 320 m | 82% |
| ふ | 福島県田村郡小野町 | [37.28350, 140.61127](https://www.openstreetmap.org/?mlat=37.28350&mlon=140.61127#map=17/37.28350/140.61127) | 304 m | 72% |
| へ | 大分県中津市 | [33.42739, 131.20369](https://www.openstreetmap.org/?mlat=33.42739&mlon=131.20369#map=17/33.42739/131.20369) | 500 m | 100% |
| ほ | 広島県東広島市 | [34.32095, 132.80350](https://www.openstreetmap.org/?mlat=34.32095&mlon=132.80350#map=17/34.32095/132.80350) | 200 m | 80% |
| ま | 茨城県土浦市 | [36.12156, 140.22593](https://www.openstreetmap.org/?mlat=36.12156&mlon=140.22593#map=17/36.12156/140.22593) | 180 m | 80% |
| み | 島根県安来市 | [35.37400, 133.28343](https://www.openstreetmap.org/?mlat=35.37400&mlon=133.28343#map=17/35.37400/133.28343) | 210 m | 76% |
| む | 大阪府大阪市 | [34.64274, 135.45861](https://www.openstreetmap.org/?mlat=34.64274&mlon=135.45861#map=17/34.64274/135.45861) | 200 m | 74% |
| め | 奈良県山辺郡山添村 | [34.67395, 136.01658](https://www.openstreetmap.org/?mlat=34.67395&mlon=136.01658#map=17/34.67395/136.01658) | 210 m | 78% |
| も | 千葉県富津市 | [35.20572, 139.96142](https://www.openstreetmap.org/?mlat=35.20572&mlon=139.96142#map=17/35.20572/139.96142) | 200 m | 87% |
| や | 山形県北村山郡大石田町 | [38.60901, 140.37154](https://www.openstreetmap.org/?mlat=38.60901&mlon=140.37154#map=17/38.60901/140.37154) | 304 m | 82% |
| ゆ | 山口県山口市 | [34.42137, 131.60956](https://www.openstreetmap.org/?mlat=34.42137&mlon=131.60956#map=17/34.42137/131.60956) | 500 m | 71% |
| よ | 宮城県刈田郡蔵王町 | [38.12998, 140.64888](https://www.openstreetmap.org/?mlat=38.12998&mlon=140.64888#map=17/38.12998/140.64888) | 500 m | 84% |
| ら | 山形県最上郡鮭川村 | [38.82362, 140.20275](https://www.openstreetmap.org/?mlat=38.82362&mlon=140.20275#map=17/38.82362/140.20275) | 304 m | 81% |
| り | 長野県木曽郡木曽町 | [35.86633, 137.58268](https://www.openstreetmap.org/?mlat=35.86633&mlon=137.58268#map=17/35.86633/137.58268) | 230 m | 89% |
| る | 愛知県瀬戸市 | [35.20604, 137.10522](https://www.openstreetmap.org/?mlat=35.20604&mlon=137.10522#map=17/35.20604/137.10522) | 200 m | 75% |
| れ | 大分県竹田市 | [33.01175, 131.24951](https://www.openstreetmap.org/?mlat=33.01175&mlon=131.24951#map=17/33.01175/131.24951) | 500 m | 87% |
| ろ | 福岡県田川郡香春町 | [33.66464, 130.88241](https://www.openstreetmap.org/?mlat=33.66464&mlon=130.88241#map=17/33.66464/130.88241) | 210 m | 81% |
| わ | 岩手県遠野市 | [39.21366, 141.45401](https://www.openstreetmap.org/?mlat=39.21366&mlon=141.45401#map=17/39.21366/141.45401) | 180 m | 80% |
| を | 埼玉県入間郡越生町 | [35.97448, 139.27894](https://www.openstreetmap.org/?mlat=35.97448&mlon=139.27894#map=17/35.97448/139.27894) | 200 m | 73% |
| ん | 三重県多気郡大台町 | [34.38847, 136.31437](https://www.openstreetmap.org/?mlat=34.38847&mlon=136.31437#map=17/34.38847/136.31437) | 220 m | 88% |

記号のパーツ（濁点・半濁点・句読点）の場所と、合成した文字の作り方は [README.txt](README.txt) にあります。

## 作り方を再現する

`source/` に、道路データの抽出から探索・フォント化までのプログラムがあります。
道路データの用意は [source/docs/DATA_SETUP.md](source/docs/DATA_SETUP.md) を見てください。

```
pip install -r source/requirements.txt
python source/src/01_filter_osm.py      # 道路の抽出
python source/src/02_make_templates.py  # 文字のお手本
python source/src/03_rasterize_tiles.py
python source/src/04_search_coarse.py   # 全国を粗く探す
python source/src/05_search_refine.py   # 候補を細かく合わせる
python source/src/06_export_review.py   # ブラウザで候補を選ぶ
python source/src/07_build_font.py      # フォントにする
```

---

## English

**JitsuzaiRoad** ("real roads") is a free Japanese hiragana font whose glyphs are real road networks in Japan.
Each of the 46 hiragana was found by searching about 7.2 million road segments in OpenStreetMap for places whose
shape matches the letter; the road centerlines were then thickened into glyphs.

- Font: SIL Open Font License 1.1 / Glyph location data: ODbL 1.0
- Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)
- The font is a Produced Work of OSM data. As required by ODbL section 4.6, the derived data and the scripts used to make it are included.
