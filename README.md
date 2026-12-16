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
- くわしい入れ方と使い方は、下の「[インストールと使い方](#インストールと使い方)」にまとめました（Windows・Mac・iPhone・Android）。

## インストールと使い方

- [はじめに：どちらのフォントを入れる？](#はじめにどちらのフォントを入れる)
- [Windows](#windows)
- [Mac](#mac)
- [iPhone・iPad](#iphoneipad)
- [Android](#android)
- [困ったとき](#困ったとき)

### はじめに：どちらのフォントを入れる？

ZIP の中に .ttf が 2 つあります。両方入れても困りません。

| ファイル | アプリで選ぶときの名前 | 向いている使い方 |
|---|---|---|
| `JitsuzaiRoad-v3-Regular.ttf` | **JitsuzaiRoad v3** | 文章、画像や動画への文字入れ、資料、顔文字 |
| `JitsuzaiRoadMono-Regular.ttf` | **JitsuzaiRoad Mono** | プログラムを書くエディタ、ターミナル（文字の幅がそろいます） |

先に知っておいてほしいこと：

- **漢字は入っていません**（`彡` だけあります）。かな・英数字・記号・顔文字のためのフォントです。
  漢字を打つと、多くのアプリでは別のフォントが自動で代わりに出ます。アプリによっては空白や □ になります。
- 前の版（v2.0 の `JitsuzaiRoad-Regular.ttf`、名前は「JitsuzaiRoad」）とは名前が違うので、並べて入れても大丈夫です。v3 には v2.0 の字もすべて入っています。
- 入れたあとは、**使うアプリを一度終了して開き直してください**。開いたままのアプリには出てこないことがあります。
- 使ってよい範囲：[SIL Open Font License 1.1](OFL.txt) です。仕事の資料、動画、画像、ゲームなど商用でも無料で使えます。フォントだけを売ることはできません。

### Windows

Windows 10・11 での手順です。

**1. ダウンロードして展開する**

1. 上の **JitsuzaiRoad-Font-v3.0.zip** をクリックしてダウンロードします。
2. エクスプローラーで「ダウンロード」フォルダを開き、ZIP を**右クリック →「すべて展開」→「展開」**を押します。
   ZIP を開いただけ（展開しないまま）だと、うまくインストールできないことがあります。

**2. インストールする（どれか 1 つ）**

- **A. ダブルクリック**：展開したフォルダの `.ttf` をダブルクリック → 見本の画面の左上にある **「インストール」** を押します。
- **B. 右クリック**：`.ttf` を右クリック → **「インストール」**。
  Windows 11 で見つからないときは「その他のオプションを確認」を押すと出てきます。
  パソコンのすべてのユーザーで使いたいときは **「すべてのユーザーに対してインストール」** を選びます（管理者の権限が要ります）。
- **C. 設定から**：「設定」→「個人用設定」→「フォント」を開き、上の「ドラッグ アンド ドロップしてインストール」の枠に `.ttf` を引っぱって入れます。

**3. 入ったか確かめる**

「設定」→「個人用設定」→「フォント」の検索欄に `Jitsuzai` と打つと、「JitsuzaiRoad v3」と「JitsuzaiRoad Mono」が出てきます。

**4. アプリで使う例**

- **Word・PowerPoint・Excel**：文字を選び、「ホーム」タブのフォント名の欄に `JitsuzaiRoad` と打って選びます。
  通常版で 0 を斜線入りにしたいときは、「フォント」の画面（Ctrl＋D）→「詳細設定」→「スタイル セット」で **1** を選びます。
- **メモ帳（Windows 11）**：右上の歯車（設定）→「フォント」→「ファミリ」で選びます。
- **ペイント**：テキストツール「A」で枠を作り、上に出るフォント名の欄で選びます。
- **VS Code**：`Ctrl + ,` で設定を開き、「Font Family」の先頭に `'JitsuzaiRoad Mono', ` を足します。
  `settings.json` に直接書くときは次のようにします。漢字は後ろに書いたフォントで出ます。

  ```json
  {
    "editor.fontFamily": "'JitsuzaiRoad Mono', 'BIZ UDGothic', monospace",
    "terminal.integrated.fontFamily": "'JitsuzaiRoad Mono'"
  }
  ```

- **Windows ターミナル**：「設定」→ 左の「プロファイル」の「既定値」（または使っているプロファイル）→「外観」→「フォント フェイス」で「JitsuzaiRoad Mono」を選んで「保存」します。
- **ほかのソフト（動画編集・画像編集など）**：Windows に入れたフォントは、ほとんどのソフトのフォント一覧に出てきます。一覧で `J` のあたりを探してください。

**5. 消すとき**

「設定」→「個人用設定」→「フォント」で「JitsuzaiRoad v3」などを選び、**「アンインストール」** を押します。

### Mac

**1. ダウンロードして展開する**

1. 上の **JitsuzaiRoad-Font-v3.0.zip** をクリックしてダウンロードします。
2. Safari では自動で展開されることがあります。されないときは、Finder の「ダウンロード」で ZIP をダブルクリックすると、同じ名前のフォルダができます。

**2. インストールする**

1. `.ttf` をダブルクリックすると「Font Book」が開き、見本が出ます。
2. **「インストール」** を押します。
3. 確認の画面が出たら、入れたいフォントにチェックが付いているのを確かめて「インストール」を押します。

別のやり方：「Font Book」アプリ（Launchpad の「その他」や Spotlight で探せます）を開き、`.ttf` をウインドウに引っぱって入れても入ります。

**3. 入ったか確かめる**

Font Book の検索欄に `Jitsuzai` と打つと出てきます。

**4. アプリで使う例**

- **Pages・Keynote・Numbers**：文字を選び、右の「フォーマット」→「テキスト」（Keynote では「テキスト」タブ）のフォント名の欄で選びます。
- **テキストエディット**：「フォーマット」メニュー →「フォント」→「フォントを表示」（⌘T）で選びます。
  標準テキストで書くときは、「フォーマット」→「リッチテキストにする」にしてから選んでください。
- **Word・PowerPoint（Mac 版）**：「ホーム」タブのフォント名の欄に `JitsuzaiRoad` と打って選びます。
- **VS Code**：⌘ + , で設定を開き、Windows と同じように「Font Family」の先頭に `'JitsuzaiRoad Mono', ` を足します。漢字を出すには、後ろに `'Hiragino Sans'` などを続けます。
- **ターミナル**：「ターミナル」メニュー →「設定」→「プロファイル」→「テキスト」→ フォントの「変更…」で「JitsuzaiRoad Mono」を選びます。

**5. 消すとき**

Font Book でフォントを右クリック →「削除」を押します。

### iPhone・iPad

iPhone と iPad では、**本体全体の文字（LINE や X の画面など）をこのフォントに変えることはできません**。
次のどれかの方法で、アプリの中で使います。

**1. ダウンロードして展開する（どの方法でも最初にやります）**

1. Safari でこのページを開き、上の **JitsuzaiRoad-Font-v3.0.zip** をタップ →「ダウンロード」を押します。
2. 「ファイル」アプリを開き、「ブラウズ」→「ダウンロード」に ZIP があります。
3. ZIP を**タップすると展開され**、同じ名前のフォルダができます。中に `.ttf` があります。

**2-A. Phonto（写真に文字を入れるアプリ）で使う**

1. 「ファイル」アプリで `JitsuzaiRoad-v3-Regular.ttf` を**長押し →「共有」→「Phonto」**を選びます（一覧になければ「その他」から）。
2. Phonto が開くので **「インストール」** を押します。
3. 写真を開いて文字を入れ、フォントの一覧の **「マイフォント」（My Fonts）** から「JitsuzaiRoad v3」を選びます。

例：旅行の写真に `ここはどこでしょう？` と入れたり、`(´・ω・｀)` を添えたりできます。

**2-B. Procreate（iPad のお絵かきアプリ）で使う**

1. 作品を開き、スパナの **「アクション」→「追加」→「テキストを追加」** を押します。
2. 出てきた文字を選んだ状態で、キーボードの上の「Aa」（スタイルを編集）を押します。
3. **「フォントを読み込む」** を押し、「ファイル」アプリで `.ttf` を選びます。

「ファイル」アプリから Procreate の画面に `.ttf` を引っぱって入れても読み込めます。

**2-C. Keynote・Pages・Word などで使う（フォントを入れるアプリを使う）**

App Store の「フォントをインストールできるアプリ」を使うと、iPhone・iPad に入れたフォントを Keynote、Pages、Numbers、Word、PowerPoint などから選べるようになります。
入れ方の大まかな流れは次のとおりです（細かい画面はアプリによって違います）。

1. フォントを入れるアプリで `.ttf` を「ファイル」から読み込みます。
2. アプリの案内に従って「インストール」を押します。プロファイルを使うアプリでは、「設定」アプリに「プロファイルがダウンロードされました」と出るので、そこから「インストール」します。
3. 「設定」→「一般」→「フォント」に「JitsuzaiRoad v3」が出ていれば入っています。
4. Keynote などでは、文字を選び、筆のボタン（フォーマット）→ フォント名をタップして選びます。

### Android

Android も、**本体全体の文字をこのフォントに変えることは、ふつうはできません**（メーカーが用意した書体だけ選べる機種がほとんどです）。
フォントを読み込めるアプリの中で使います。

**1. ダウンロードして展開する**

1. Chrome でこのページを開き、上の **JitsuzaiRoad-Font-v3.0.zip** をタップしてダウンロードします。
2. 「Files」（Files by Google）などのファイルアプリで「ダウンロード」を開きます。
3. ZIP をタップ →「展開」を押すと、`.ttf` の入ったフォルダができます。
   機種によってファイルアプリの名前やボタンの名前は少し違います（「マイファイル」など）。

**2. Phonto で使う**

1. ファイルアプリで `JitsuzaiRoad-v3-Regular.ttf` を**長押し →「共有」**を押します。
2. 一覧から **「Phonto」** を選び、**「インストール」** を押します。
3. 写真に文字を入れるときに、**「マイフォント」（My Fonts）** から「JitsuzaiRoad v3」を選びます。

**ほかのアプリ**

画像・動画の編集アプリやお絵かきアプリの中には、「フォントを追加」「フォントを読み込む」で `.ttf` を選べるものがあります。アプリのフォント一覧に「＋」や「読み込み」がないか探してください。

### 困ったとき

- **一覧に出てこない**：アプリを終了して開き直してください。Windows では、それでも出ないときにパソコンを再起動するか、「すべてのユーザーに対してインストール」で入れ直してください。
- **漢字が別の字になる・□ になる**：このフォントに漢字がないためです（上の「はじめに」を見てください）。漢字の部分だけ別のフォントにしてください。
- **ほかの人のパソコンで字が変わる**：相手のパソコンにこのフォントが入っていないと、別のフォントで表示されます。渡すときは **PDF や画像に書き出す**か、相手にもフォントを入れてもらってください。
- **斜線入りの 0 にしたい**：Mono 版は最初から斜線入りです。通常版では OpenType の機能 `zero`（または `ss01`、Word では「スタイル セット 1」）を使います。Web ページでは CSS に `font-feature-settings: "zero";` と書きます。
- **前の版と混ざる**：前の版は「JitsuzaiRoad」、今の版は「JitsuzaiRoad v3」です。前の版がいらなければ、上の「消すとき」の手順で消してください。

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

- **Install (Windows):** unzip, then double-click a `.ttf` and press **Install** (or right-click → Install). In apps, choose "JitsuzaiRoad v3" or "JitsuzaiRoad Mono".
- **Install (Mac):** double-click a `.ttf` to open Font Book and press **Install**.
- **iPhone / iPad / Android:** the system font cannot be replaced. Import the `.ttf` into apps that accept custom fonts (e.g. Phonto: share the file to Phonto → Install; Procreate: Add text → Edit style → Import font), or on iPhone/iPad use a font-installer app so Keynote, Pages and Office can use it.
- Kanji are not included; most apps fall back to another font for them.
- Font: SIL Open Font License 1.1 / Glyph location data: ODbL 1.0
- Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)
- The font is a Produced Work of OSM data. As required by ODbL section 4.6, the derived location data and the scripts used to make it are included.
