# data/unlucky/ 不利の重なった負け

中央の平地全レースの、4着以下で勝ち馬と1.0秒以内だった馬。作るのは `unlucky.py record`（火曜の `review.yml`）。条件の正本は `unlucky.py` の頭。
**手で直さない・作り直さない。** 付けた時点の値を残し、半年後の答え合わせに使う（条件は `docs/追跡台帳.md`）。

`{YYYYMMDD}.json`（開催日ごと）
```
date, races[]
  race_id, venue, race_no, name, surface, distance, going, field_size
  rule        条件の版（unlucky.RULE）
  written_at  付けた時刻。次走の日より後なら、答え合わせに数えない
  horses[]    umaban, name, rank, gap(秒), ninki, odds(確定単勝), mark(◎○▲△・相手候補。無ければ印なし)
    hits      当てはまった問い → 中身（位置・4角・枠・後手・上がり）。2つ以上で「印あり」
```

印の付かなかった馬（hits が0〜1個）も、比べる相手として残す。流れや偏りの物差しは、その日までの結果だけで作った。
2026-07-26〜12-27 の50日は 2026-12-31 にさかのぼって付けた。条件を見つけた期間なので、効いた証拠には数えない。
