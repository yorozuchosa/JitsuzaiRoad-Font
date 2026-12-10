# 実在道路（JitsuzaiRoad Font v2.0）

日本の実在する道路網（OpenStreetMap）から、ひらがな・カタカナ・数字・記号の形と重なる場所を全国探索し、
見つかった道路の中心線をそのまま太らせて文字にした日本語フォントです。

![フォント見本](specimen.png)

![全角・半角混在見本](specimen_mixed.png)

## ダウンロード

**[JitsuzaiRoad-Font-v2.0.zip](https://github.com/yorozuchosa/JitsuzaiRoad-Font/releases/latest/download/JitsuzaiRoad-Font-v2.0.zip)**（[リリースのページ](https://github.com/yorozuchosa/JitsuzaiRoad-Font/releases/latest) からも取れます）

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
- データの時点：OpenStreetMap 2026-12-03

## カタカナ 46 文字の場所（v2.0）

座標をクリックすると OpenStreetMap の地図が開きます。

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 |
|---|---|---|---|---|
| ア | 新潟県糸魚川市 | [37.01514, 137.99624](https://www.openstreetmap.org/?mlat=37.01514&mlon=137.99624#map=17/37.01514/137.99624) | 220 m | 85% |
| イ | 長野県伊那市 | [35.87025, 138.03262](https://www.openstreetmap.org/?mlat=35.87025&mlon=138.03262#map=17/35.87025/138.03262) | 220 m | 97% |
| ウ | 大分県竹田市 | [33.00181, 131.40289](https://www.openstreetmap.org/?mlat=33.00181&mlon=131.40289#map=17/33.00181/131.40289) | 500 m | 83% |
| エ | 鹿児島県南さつま市 | [31.39112, 130.20420](https://www.openstreetmap.org/?mlat=31.39112&mlon=130.20420#map=17/31.39112/130.20420) | 200 m | 93% |
| オ | 北海道士別市 | [44.13528, 142.43660](https://www.openstreetmap.org/?mlat=44.13528&mlon=142.43660#map=17/44.13528/142.43660) | 336 m | 91% |
| カ | 茨城県桜川市 | [36.38846, 140.13333](https://www.openstreetmap.org/?mlat=36.38846&mlon=140.13333#map=17/36.38846/140.13333) | 190 m | 84% |
| キ | 静岡県磐田市 | [34.71046, 137.88046](https://www.openstreetmap.org/?mlat=34.71046&mlon=137.88046#map=17/34.71046/137.88046) | 230 m | 93% |
| ク | 茨城県久慈郡大子町 | [36.80241, 140.37135](https://www.openstreetmap.org/?mlat=36.80241&mlon=140.37135#map=17/36.80241/140.37135) | 368 m | 86% |
| ケ | 秋田県由利本荘市 | [39.39475, 140.22085](https://www.openstreetmap.org/?mlat=39.39475&mlon=140.22085#map=17/39.39475/140.22085) | 200 m | 90% |
| コ | 北海道野付郡別海町 | [43.47767, 145.11220](https://www.openstreetmap.org/?mlat=43.47767&mlon=145.11220#map=17/43.47767/145.11220) | 1900 m | 95% |
| サ | 兵庫県神戸市 | [34.82923, 135.16342](https://www.openstreetmap.org/?mlat=34.82923&mlon=135.16342#map=17/34.82923/135.16342) | 304 m | 78% |
| シ | 長崎県長崎市 | [32.83359, 129.78482](https://www.openstreetmap.org/?mlat=32.83359&mlon=129.78482#map=17/32.83359/129.78482) | 233 m | 68% |
| ス | 群馬県吾妻郡東吾妻町 | [36.51293, 138.76390](https://www.openstreetmap.org/?mlat=36.51293&mlon=138.76390#map=17/36.51293/138.76390) | 210 m | 88% |
| セ | 福岡県朝倉市 | [33.38751, 130.68768](https://www.openstreetmap.org/?mlat=33.38751&mlon=130.68768#map=17/33.38751/130.68768) | 210 m | 80% |
| ソ | 奈良県宇陀市 | [34.53046, 136.03224](https://www.openstreetmap.org/?mlat=34.53046&mlon=136.03224#map=17/34.53046/136.03224) | 190 m | 92% |
| タ | 鹿児島県志布志市 | [31.59184, 131.13818](https://www.openstreetmap.org/?mlat=31.59184&mlon=131.13818#map=17/31.59184/131.13818) | 336 m | 83% |
| チ | 千葉県野田市 | [35.96914, 139.89023](https://www.openstreetmap.org/?mlat=35.96914&mlon=139.89023#map=17/35.96914/139.89023) | 190 m | 90% |
| ツ | 北海道樺戸郡新十津川町 | [43.62028, 141.58839](https://www.openstreetmap.org/?mlat=43.62028&mlon=141.58839#map=17/43.62028/141.58839) | 475 m | 75% |
| テ | 北海道利尻郡利尻富士町 | [45.12646, 141.29716](https://www.openstreetmap.org/?mlat=45.12646&mlon=141.29716#map=17/45.12646/141.29716) | 200 m | 87% |
| ト | 奈良県大和郡山市 | [34.65846, 135.79170](https://www.openstreetmap.org/?mlat=34.65846&mlon=135.79170#map=17/34.65846/135.79170) | 210 m | 98% |
| ナ | 北海道阿寒郡鶴居村 | [43.25608, 144.22612](https://www.openstreetmap.org/?mlat=43.25608&mlon=144.22612#map=17/43.25608/144.22612) | 525 m | 94% |
| ニ | 群馬県利根郡片品村 | [36.77933, 139.23115](https://www.openstreetmap.org/?mlat=36.77933&mlon=139.23115#map=17/36.77933/139.23115) | 320 m | 92% |
| ヌ | 兵庫県豊岡市 | [35.49680, 134.99554](https://www.openstreetmap.org/?mlat=35.49680&mlon=134.99554#map=17/35.49680/134.99554) | 210 m | 81% |
| ネ | 長野県上田市 | [36.33572, 138.23296](https://www.openstreetmap.org/?mlat=36.33572&mlon=138.23296#map=17/36.33572/138.23296) | 304 m | 74% |
| ノ | 岐阜県恵那市 | [35.48074, 137.36436](https://www.openstreetmap.org/?mlat=35.48074&mlon=137.36436#map=17/35.48074/137.36436) | 336 m | 97% |
| ハ | 群馬県高崎市 | [36.45517, 138.80155](https://www.openstreetmap.org/?mlat=36.45517&mlon=138.80155#map=17/36.45517/138.80155) | 304 m | 94% |
| ヒ | 徳島県名西郡石井町 | [34.08095, 134.45987](https://www.openstreetmap.org/?mlat=34.08095&mlon=134.45987#map=17/34.08095/134.45987) | 200 m | 91% |
| フ | 岡山県真庭市 | [34.90738, 133.62723](https://www.openstreetmap.org/?mlat=34.90738&mlon=133.62723#map=17/34.90738/133.62723) | 190 m | 92% |
| ヘ | 北海道美唄市 | [43.34144, 141.95824](https://www.openstreetmap.org/?mlat=43.34144&mlon=141.95824#map=17/43.34144/141.95824) | 500 m | 98% |
| ホ | 三重県熊野市 | [33.90029, 135.96260](https://www.openstreetmap.org/?mlat=33.90029&mlon=135.96260#map=17/33.90029/135.96260) | 500 m | 68% |
| マ | 山形県新庄市 | [38.75207, 140.20190](https://www.openstreetmap.org/?mlat=38.75207&mlon=140.20190#map=17/38.75207/140.20190) | 304 m | 87% |
| ミ | 群馬県前橋市 | [36.51645, 139.14005](https://www.openstreetmap.org/?mlat=36.51645&mlon=139.14005#map=17/36.51645/139.14005) | 210 m | 79% |
| ム | 秋田県湯沢市 | [39.18158, 140.55505](https://www.openstreetmap.org/?mlat=39.18158&mlon=140.55505#map=17/39.18158/140.55505) | 336 m | 85% |
| メ | 千葉県富津市 | [35.21479, 139.87827](https://www.openstreetmap.org/?mlat=35.21479&mlon=139.87827#map=17/35.21479/139.87827) | 160 m | 94% |
| モ | 奈良県天理市 | [34.60944, 135.79534](https://www.openstreetmap.org/?mlat=34.60944&mlon=135.79534#map=17/34.60944/135.79534) | 320 m | 90% |
| ヤ | 北海道虻田郡倶知安町 | [42.89789, 140.77237](https://www.openstreetmap.org/?mlat=42.89789&mlon=140.77237#map=17/42.89789/140.77237) | 200 m | 90% |
| ユ | 秋田県大仙市 | [39.53667, 140.26431](https://www.openstreetmap.org/?mlat=39.53667&mlon=140.26431#map=17/39.53667/140.26431) | 190 m | 97% |
| ヨ | 愛媛県伊予郡松前町 | [33.79076, 132.74084](https://www.openstreetmap.org/?mlat=33.79076&mlon=132.74084#map=17/33.79076/132.74084) | 320 m | 94% |
| ラ | 茨城県東茨城郡茨城町 | [36.24676, 140.42978](https://www.openstreetmap.org/?mlat=36.24676&mlon=140.42978#map=17/36.24676/140.42978) | 200 m | 93% |
| リ | 大分県豊後大野市 | [33.01288, 131.43109](https://www.openstreetmap.org/?mlat=33.01288&mlon=131.43109#map=17/33.01288/131.43109) | 200 m | 86% |
| ル | 北海道名寄市 | [44.39758, 142.55553](https://www.openstreetmap.org/?mlat=44.39758&mlon=142.55553#map=17/44.39758/142.55553) | 220 m | 90% |
| レ | 石川県輪島市 | [37.41747, 137.08946](https://www.openstreetmap.org/?mlat=37.41747&mlon=137.08946#map=17/37.41747/137.08946) | 170 m | 93% |
| ロ | 北海道野付郡別海町 | [43.47082, 144.87105](https://www.openstreetmap.org/?mlat=43.47082&mlon=144.87105#map=17/43.47082/144.87105) | 800 m | 96% |
| ワ | 福岡県那珂川市 | [33.52236, 130.42614](https://www.openstreetmap.org/?mlat=33.52236&mlon=130.42614#map=17/33.52236/130.42614) | 190 m | 90% |
| ヲ | 北海道河西郡芽室町 | [42.76947, 142.94744](https://www.openstreetmap.org/?mlat=42.76947&mlon=142.94744#map=17/42.76947/142.94744) | 336 m | 90% |
| ン | 北海道名寄市 | [44.34424, 142.48943](https://www.openstreetmap.org/?mlat=44.34424&mlon=142.48943#map=17/44.34424/142.48943) | 320 m | 91% |

## 数字・記号・濁点 26 文字の場所（v2.0）

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 |
|---|---|---|---|---|
| ０ | 北海道幌泉郡えりも町 | [42.01648, 143.26078](https://www.openstreetmap.org/?mlat=42.01648&mlon=143.26078#map=17/42.01648/143.26078) | 320 m | 99% |
| １ | 滋賀県長浜市 | [35.63743, 136.15958](https://www.openstreetmap.org/?mlat=35.63743&mlon=136.15958#map=17/35.63743/136.15958) | 4049 m | 91% |
| ２ | 北海道紋別郡興部町 | [44.42277, 143.05923](https://www.openstreetmap.org/?mlat=44.42277&mlon=143.05923#map=17/44.42277/143.05923) | 475 m | 88% |
| ３ | 北海道勇払郡むかわ町 | [42.56694, 142.04928](https://www.openstreetmap.org/?mlat=42.56694&mlon=142.04928#map=17/42.56694/142.04928) | 210 m | 80% |
| ４ | 宮崎県都城市 | [31.85461, 131.08195](https://www.openstreetmap.org/?mlat=31.85461&mlon=131.08195#map=17/31.85461/131.08195) | 288 m | 93% |
| ５ | 福島県安達郡大玉村 | [37.53256, 140.30071](https://www.openstreetmap.org/?mlat=37.53256&mlon=140.30071#map=17/37.53256/140.30071) | 180 m | 79% |
| ６ | 広島県山県郡北広島町 | [34.64562, 132.40261](https://www.openstreetmap.org/?mlat=34.64562&mlon=132.40261#map=17/34.64562/132.40261) | 213 m | 86% |
| ７ | 岡山県津山市 | [35.21156, 134.11059](https://www.openstreetmap.org/?mlat=35.21156&mlon=134.11059#map=17/35.21156/134.11059) | 160 m | 93% |
| ８ | 宮崎県宮崎市 | [31.84550, 131.36999](https://www.openstreetmap.org/?mlat=31.84550&mlon=131.36999#map=17/31.84550/131.36999) | 478 m | 72% |
| ９ | 熊本県人吉市 | [32.12026, 130.81346](https://www.openstreetmap.org/?mlat=32.12026&mlon=130.81346#map=17/32.12026/130.81346) | 457 m | 85% |
| ー | 北海道利尻郡利尻富士町 | [45.16284, 141.32701](https://www.openstreetmap.org/?mlat=45.16284&mlon=141.32701#map=17/45.16284/141.32701) | 3318 m | 94% |
| ・ | 栃木県那須塩原市 | [37.10600, 139.92744](https://www.openstreetmap.org/?mlat=37.10600&mlon=139.92744#map=17/37.10600/139.92744) | 1321 m | 94% |
| ！ | 北海道河西郡中札内村 | [42.59245, 142.88060](https://www.openstreetmap.org/?mlat=42.59245&mlon=142.88060#map=17/42.59245/142.88060) | 1800 m | 97% |
| ？ | 山梨県南巨摩郡南部町 | [35.20973, 138.48551](https://www.openstreetmap.org/?mlat=35.20973&mlon=138.48551#map=17/35.20973/138.48551) | 180 m | 93% |
| 、 | 宮城県栗原市 | [38.93266, 140.81491](https://www.openstreetmap.org/?mlat=38.93266&mlon=140.81491#map=17/38.93266/140.81491) | 403 m | 90% |
| 。 | 北海道砂川市 | [43.48681, 141.95534](https://www.openstreetmap.org/?mlat=43.48681&mlon=141.95534#map=17/43.48681/141.95534) | 216 m | 90% |
| 「 | 長野県南佐久郡川上村 | [35.95594, 138.65205](https://www.openstreetmap.org/?mlat=35.95594&mlon=138.65205#map=17/35.95594/138.65205) | 156 m | 100% |
| 」 | 北海道虻田郡喜茂別町 | [42.78640, 140.93699](https://www.openstreetmap.org/?mlat=42.78640&mlon=140.93699#map=17/42.78640/140.93699) | 203 m | 97% |
| （ | 佐賀県武雄市 | [33.20863, 130.00297](https://www.openstreetmap.org/?mlat=33.20863&mlon=130.00297#map=17/33.20863/130.00297) | 190 m | 98% |
| ） | 栃木県宇都宮市 | [36.57323, 139.96509](https://www.openstreetmap.org/?mlat=36.57323&mlon=139.96509#map=17/36.57323/139.96509) | 220 m | 98% |
| ￥ | 熊本県菊池市 | [32.92689, 130.74433](https://www.openstreetmap.org/?mlat=32.92689&mlon=130.74433#map=17/32.92689/130.74433) | 200 m | 68% |
| ％ | 石川県白山市 | [36.51920, 136.57837](https://www.openstreetmap.org/?mlat=36.51920&mlon=136.57837#map=17/36.51920/136.57837) | 200 m | 70% |
| ＠ | 茨城県東茨城郡城里町 | [36.47710, 140.31842](https://www.openstreetmap.org/?mlat=36.47710&mlon=140.31842#map=17/36.47710/140.31842) | 200 m | 66% |
| ＋ | 北海道宗谷郡猿払村 | [45.19548, 142.30614](https://www.openstreetmap.org/?mlat=45.19548&mlon=142.30614#map=17/45.19548/142.30614) | 806 m | 98% |
| ゛ | 静岡県島田市 | [34.86971, 138.16333](https://www.openstreetmap.org/?mlat=34.86971&mlon=138.16333#map=17/34.86971/138.16333) | 170 m | 80% |
| ゜ | 新潟県長岡市 | [37.42894, 138.74785](https://www.openstreetmap.org/?mlat=37.42894&mlon=138.74785#map=17/37.42894/138.74785) | 525 m | 94% |

## ひらがな 46 文字の場所（v0.1 固定 30 字 ＋ v2.0 再探索 16 字）

| 字 | 場所 | 座標 | 枠の大きさ | 形の一致度 | 由来 |
|---|---|---|---|---|---|
| あ | 千葉県香取市 | [35.79268, 140.60792](https://www.openstreetmap.org/?mlat=35.79268&mlon=140.60792#map=17/35.79268/140.60792) | 304 m | 76% | v0.1 |
| い | 秋田県南秋田郡大潟村 | [39.99007, 140.06387](https://www.openstreetmap.org/?mlat=39.99007&mlon=140.06387#map=17/39.99007/140.06387) | 500 m | 83% | v0.1 |
| う | 大分県玖珠郡九重町 | [33.26040, 131.28209](https://www.openstreetmap.org/?mlat=33.26040&mlon=131.28209#map=17/33.26040/131.28209) | 800 m | 87% | v0.1 |
| え | 広島県三次市 | [34.69364, 132.91712](https://www.openstreetmap.org/?mlat=34.69364&mlon=132.91712#map=17/34.69364/132.91712) | 375 m | 77% | v0.1 |
| お | 山口県周南市 | [34.01187, 131.83345](https://www.openstreetmap.org/?mlat=34.01187&mlon=131.83345#map=17/34.01187/131.83345) | 180 m | 64% | v2.0 再探索 |
| か | 群馬県利根郡みなかみ町 | [36.67658, 138.96900](https://www.openstreetmap.org/?mlat=36.67658&mlon=138.96900#map=17/36.67658/138.96900) | 200 m | 80% | v2.0 再探索 |
| き | 兵庫県南あわじ市 | [34.30278, 134.74165](https://www.openstreetmap.org/?mlat=34.30278&mlon=134.74165#map=17/34.30278/134.74165) | 190 m | 81% | v2.0 再探索 |
| く | 北海道宗谷郡猿払村 | [45.21908, 142.09543](https://www.openstreetmap.org/?mlat=45.21908&mlon=142.09543#map=17/45.21908/142.09543) | 200 m | 97% | v0.1 |
| け | 富山県砺波市 | [36.64418, 136.92016](https://www.openstreetmap.org/?mlat=36.64418&mlon=136.92016#map=17/36.64418/136.92016) | 210 m | 85% | v0.1 |
| こ | 千葉県木更津市 | [35.33236, 140.02761](https://www.openstreetmap.org/?mlat=35.33236&mlon=140.02761#map=17/35.33236/140.02761) | 500 m | 87% | v0.1 |
| さ | 和歌山県新宮市 | [33.76227, 135.80662](https://www.openstreetmap.org/?mlat=33.76227&mlon=135.80662#map=17/33.76227/135.80662) | 475 m | 79% | v0.1 |
| し | 神奈川県愛甲郡清川村 | [35.51247, 139.25886](https://www.openstreetmap.org/?mlat=35.51247&mlon=139.25886#map=17/35.51247/139.25886) | 210 m | 95% | v0.1 |
| す | 宮城県石巻市 | [38.51804, 141.34208](https://www.openstreetmap.org/?mlat=38.51804&mlon=141.34208#map=17/38.51804/141.34208) | 200 m | 86% | v0.1 |
| せ | 新潟県長岡市 | [37.42276, 138.83923](https://www.openstreetmap.org/?mlat=37.42276&mlon=138.83923#map=17/37.42276/138.83923) | 220 m | 86% | v0.1 |
| そ | 広島県東広島市 | [34.56637, 132.81639](https://www.openstreetmap.org/?mlat=34.56637&mlon=132.81639#map=17/34.56637/132.81639) | 500 m | 75% | v2.0 再探索 |
| た | 島根県松江市 | [35.45105, 133.13051](https://www.openstreetmap.org/?mlat=35.45105&mlon=133.13051#map=17/35.45105/133.13051) | 190 m | 79% | v0.1 |
| ち | 宮城県加美郡加美町 | [38.68385, 140.68043](https://www.openstreetmap.org/?mlat=38.68385&mlon=140.68043#map=17/38.68385/140.68043) | 336 m | 83% | v0.1 |
| つ | 広島県福山市 | [34.37224, 133.35812](https://www.openstreetmap.org/?mlat=34.37224&mlon=133.35812#map=17/34.37224/133.35812) | 190 m | 95% | v0.1 |
| て | 大分県玖珠郡九重町 | [33.20151, 131.21592](https://www.openstreetmap.org/?mlat=33.20151&mlon=131.21592#map=17/33.20151/131.21592) | 220 m | 89% | v0.1 |
| と | 和歌山県田辺市 | [33.84908, 135.58115](https://www.openstreetmap.org/?mlat=33.84908&mlon=135.58115#map=17/33.84908/135.58115) | 550 m | 88% | v0.1 |
| な | 兵庫県養父市 | [35.37839, 134.81796](https://www.openstreetmap.org/?mlat=35.37839&mlon=134.81796#map=17/35.37839/134.81796) | 200 m | 61% | v2.0 再探索 |
| に | 秋田県南秋田郡大潟村 | [40.00622, 139.96627](https://www.openstreetmap.org/?mlat=40.00622&mlon=139.96627#map=17/40.00622/139.96627) | 200 m | 83% | v0.1 |
| ぬ | 新潟県三条市 | [37.52855, 139.06199](https://www.openstreetmap.org/?mlat=37.52855&mlon=139.06199#map=17/37.52855/139.06199) | 1312 m | 72% | v0.1 |
| ね | 三重県多気郡大台町 | [34.38440, 136.37500](https://www.openstreetmap.org/?mlat=34.38440&mlon=136.37500#map=17/34.38440/136.37500) | 500 m | 71% | v2.0 再探索 |
| の | 秋田県北秋田市 | [40.18901, 140.41975](https://www.openstreetmap.org/?mlat=40.18901&mlon=140.41975#map=17/40.18901/140.41975) | 190 m | 70% | v2.0 再探索 |
| は | 愛知県みよし市 | [35.08282, 137.09306](https://www.openstreetmap.org/?mlat=35.08282&mlon=137.09306#map=17/35.08282/137.09306) | 180 m | 71% | v2.0 再探索 |
| ひ | 千葉県南房総市 | [35.07550, 139.83172](https://www.openstreetmap.org/?mlat=35.07550&mlon=139.83172#map=17/35.07550/139.83172) | 320 m | 82% | v0.1 |
| ふ | 福島県田村郡小野町 | [37.28350, 140.61127](https://www.openstreetmap.org/?mlat=37.28350&mlon=140.61127#map=17/37.28350/140.61127) | 304 m | 72% | v0.1 |
| へ | 大分県中津市 | [33.42739, 131.20369](https://www.openstreetmap.org/?mlat=33.42739&mlon=131.20369#map=17/33.42739/131.20369) | 500 m | 100% | v0.1 |
| ほ | 青森県上北郡七戸町 | [40.76260, 141.18501](https://www.openstreetmap.org/?mlat=40.76260&mlon=141.18501#map=17/40.76260/141.18501) | 320 m | 76% | v2.0 再探索 |
| ま | 茨城県土浦市 | [36.12156, 140.22593](https://www.openstreetmap.org/?mlat=36.12156&mlon=140.22593#map=17/36.12156/140.22593) | 180 m | 80% | v0.1 |
| み | 新潟県新潟市 | [37.87270, 139.07096](https://www.openstreetmap.org/?mlat=37.87270&mlon=139.07096#map=17/37.87270/139.07096) | 200 m | 68% | v2.0 再探索 |
| む | 埼玉県幸手市 | [36.05538, 139.72504](https://www.openstreetmap.org/?mlat=36.05538&mlon=139.72504#map=17/36.05538/139.72504) | 336 m | 68% | v2.0 再探索 |
| め | 埼玉県比企郡嵐山町 | [36.07294, 139.31061](https://www.openstreetmap.org/?mlat=36.07294&mlon=139.31061#map=17/36.07294/139.31061) | 500 m | 60% | v2.0 再探索 |
| も | 千葉県富津市 | [35.20572, 139.96142](https://www.openstreetmap.org/?mlat=35.20572&mlon=139.96142#map=17/35.20572/139.96142) | 200 m | 87% | v0.1 |
| や | 福島県河沼郡会津坂下町 | [37.53655, 139.79720](https://www.openstreetmap.org/?mlat=37.53655&mlon=139.79720#map=17/37.53655/139.79720) | 210 m | 82% | v2.0 再探索 |
| ゆ | 福岡県宗像市 | [33.79487, 130.60894](https://www.openstreetmap.org/?mlat=33.79487&mlon=130.60894#map=17/33.79487/130.60894) | 475 m | 71% | v2.0 再探索 |
| よ | 石川県加賀市 | [36.35057, 136.32411](https://www.openstreetmap.org/?mlat=36.35057&mlon=136.32411#map=17/36.35057/136.32411) | 200 m | 78% | v2.0 再探索 |
| ら | 長野県長野市 | [36.71745, 138.01963](https://www.openstreetmap.org/?mlat=36.71745&mlon=138.01963#map=17/36.71745/138.01963) | 190 m | 76% | v2.0 再探索 |
| り | 長野県木曽郡木曽町 | [35.86633, 137.58268](https://www.openstreetmap.org/?mlat=35.86633&mlon=137.58268#map=17/35.86633/137.58268) | 230 m | 89% | v0.1 |
| る | 愛知県瀬戸市 | [35.20604, 137.10522](https://www.openstreetmap.org/?mlat=35.20604&mlon=137.10522#map=17/35.20604/137.10522) | 200 m | 75% | v0.1 |
| れ | 大分県竹田市 | [33.01175, 131.24951](https://www.openstreetmap.org/?mlat=33.01175&mlon=131.24951#map=17/33.01175/131.24951) | 500 m | 87% | v0.1 |
| ろ | 福岡県田川郡香春町 | [33.66464, 130.88241](https://www.openstreetmap.org/?mlat=33.66464&mlon=130.88241#map=17/33.66464/130.88241) | 210 m | 81% | v0.1 |
| わ | 岩手県遠野市 | [39.21366, 141.45401](https://www.openstreetmap.org/?mlat=39.21366&mlon=141.45401#map=17/39.21366/141.45401) | 180 m | 80% | v0.1 |
| を | 埼玉県入間郡越生町 | [35.97448, 139.27894](https://www.openstreetmap.org/?mlat=35.97448&mlon=139.27894#map=17/35.97448/139.27894) | 200 m | 73% | v0.1 |
| ん | 三重県多気郡大台町 | [34.38847, 136.31437](https://www.openstreetmap.org/?mlat=34.38847&mlon=136.31437#map=17/34.38847/136.31437) | 220 m | 88% | v0.1 |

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

**JitsuzaiRoad (v2.0)** ("real roads") is a free Japanese font (hiragana, katakana, digits, symbols, and halfwidth ASCII — 210 glyphs) traced from real road networks in Japan found in OpenStreetMap.
Each glyph was discovered by searching Japan's road network for places whose road centerlines match the character shape, then thickened to a uniform stroke width.

- Font: SIL Open Font License 1.1 / Glyph location data: ODbL 1.0
- Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)
- The font is a Produced Work of OSM data. As required by ODbL section 4.6, the derived location data and the scripts used to make it are included.
