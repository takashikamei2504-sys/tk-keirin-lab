# LAB BOX6 の再現手順

Python 3.12、NumPy、lxmlを使用。研究ブランチ内の `research/box6` だけで動作する。収支の単位は円。固定候補の本番採用には別途手動承認が必要。

## 入力

|用途|出典・固定版|
|---|---|
|2024年1月〜2026年の男子出走表・着順・2車単と3連単払戻|既存LABの `lab-2t-annual-data` ブランチにある月別マニフェストを使用。各CSVのGit blob SHAを検証。[Kenseimk/keirin-data](https://github.com/Kenseimk/keirin-data/tree/26fedb919704fd65ce4af4ebb8cb802f589d0040)|
|7車2車複の補完|全選手の氏名・車番、開催日、場、レース番号、上位3着、2車単・3連単払戻が一致する行を利用。補助CSVの2車複欄を使用。[kdreams月別CSV](https://github.com/tatsuki817/keirin-ai-complete/tree/1d86f9d4ea107f8344c5f15a0ca799c7e5e5bcdf/data/history/kdreams)|
|9車2車複の補完|Kドリームスの対象開催日の結果一覧から「2車連 → 複」を明示する単一組合せを抽出。開催・R識別子と確定1・2着車番を検証。処理は `refunds.py`、固定取得値は `refund9.json.gz`。|
|長期の並び補完|毎月4・11・18・25日のKドリームス出走表の「並び予想」。全車番・全員の名前が合うカードのみ。競りや重複、欠落を含む並びは対象外。取得範囲は開催場により異なる。|
|2026年9月12日〜12月10日|既存LABが使用する[日別カード](https://github.com/kurinaka12-afk/keirin-app-data/tree/f786f62322803edef02d1106de970d8f75df7147)。払戻欄が旧形式のときは、[別保存の結果](https://github.com/snarfnet/keirin-data/tree/3038590bca320e1fabafff60a34807d0e99dfa85)のレースID、掲載選手の車番・氏名、上位3着との一致を要する。|

「地元」は登録府県と開催場コードに対応する府県の一致。地区は登録府県から分類する。登録府県を復元できない行では地元・地区を欠測とする。借り上げ開催等で大会の地元を別定義する研究には別照合が必要。

## 再計算

以下は研究フォルダから実行する。4つの入力パスは上記固定版のGitチェックアウトを使用する。補完済みの払戻と並びは同梱してある。結果の完全再現には同梱版を使う。

```sh
python -m pip install numpy lxml
python -m unittest -v
python study.py /data/monthly/keirin_data /data/aux/data/history/kdreams /data/feed /data/typed-results
python report.py
```

Kドリームスの補完値を再取得する場合は、別の作業コピーで以下を実行する。過去ページが訂正されると取得値が変わる。

```sh
python refunds.py /data/monthly/keirin_data /tmp/box6-refunds
python linecards.py /data/monthly/keirin_data /tmp/box6-linecards
```

## 読み方

`results.json` に月別の候補母数・券種別の照合件数、特徴量別収録件数、期間別の検証指標を保存する。券種間には同一レースが含まれる。券種別件数の合計はユニークな開催レース数にはならない。短期の条件は長期確証と分けて表示する。95%区間は実測払戻の週単位再標本化による近似で、将来の払戻を保証しない。未観測日・構造変化・選択的欠損の不確実性は別途評価を要する。

## 払戻の独立照合

7車2車複について、精算対象から月ごとに乱数シード固定で2件ずつ選び、24か月48件をKドリームスの券種明示欄まで照合した。48件すべてで車番と100円当たり払戻が一致した。[照合先と結果](quinella-audit.json)

9車を含む開催では435開催日分の結果一覧を取得した。並び補完の保存版には全員の車番・氏名の照合用ハッシュを格納する。

今回の並び補完は対象714開催日のうち524開催日（取得時点4,909カード）で固定した。残る190開催日は取得途中のアクセス制限により未収録。取得順は開催場コード順であり、地域別の収録に偏りがある。研究対象に実際に結合できた件数は月別収録表の「並び照合」を参照。
