# オッズを使わない勝率は、確定オッズに上積みできるか（検証用。本番では使わない）

- データ：[JRA日本中央競馬会 Horse Racing Dataset](https://www.kaggle.com/datasets/takamotoki/jra-horse-racing-dataset)（takamotoki、CC BY 4.0、1986-01-05〜2021-07-31。掲載者の説明では netkeiba から集めたもの）。加工（列の選び出し・材料の計算・集計）をしている。
- **元のデータはこのリポジトリに置かない。** GitHub Actions の実行中だけ読み、実行が終われば消える。ログに出すのは件数・率・係数などの集計だけで、馬ごと・レースごとの行は出さない。
- 合否の決めごとは `決めごと.md`（結果を見る前に書いた）。
- 動かし方：`stage.txt` に段階の名前を書いて、この枝に push する。定期の起動は付けない。main には入れない。
