# data/kaiko/ 重賞の回顧

印を付けた馬・3着以内の馬が、なぜ走ったか・走らなかったかの記録。作るのは `kaiko.py`、書き方の正本は `docs/重賞の回顧手順.md`。
手で直さず、`kaiko.py fill` を通す（点検と、機械で決める項目の計算が入る）。

| ファイル | 中身 |
|---|---|
| `{race_id}.json` | 1レースの回顧（下の形） |
| `nar/{race_id}.json` | 地方のダート交流重賞の結果・流れ・バイアス。火曜の `review.yml` が取る（keiba.go.jp はセッションから届かない） |
| `jra_extra_2026.json` | `data_jra/` に無かった馬場状態とコーナーの並び（2026-07-26〜12-28）。それ以降は `data_jra/` に入る |

```
race_id, org(jra/nar), date, venue, race_no, name, grade, surface, distance, going, field_size
written_at   書いた時刻。次走より後に書いた分は「さかのぼり」とし、効いたかの判定に数えない
backfilled   レースから14日より後に書いた
pace / bias  機械が決めた流れと、その日の偏り（そのレースを除く）
race_note, sources[id, title, url]
horses[]     umaban, name, mark(◎○▲△/partners/null), why(対象になった理由)
  facts      着順・人気・着差・通過・上がり・4角の並び・馬体重・flags(逆らった好走)
             early_shift（最初のコーナーの位置が近3走の平均より頭数の何割うしろか。＋がうしろ）
  prev       1つ前の走りの事実（日付・場・着順・間隔・海外か）
  items      馬場・距離・不利・位置取り・砂・ペース・バイアス・臨戦 → {v, ev[basis, text, src]}。無い項目は「不明」
             不利・位置取りには tags[kind, place, said]（不利の種類・起きた所・出典に書かれた事実）
  causes     理由 → {item, dir(+/-), text, cond(起きる条件)}
  summary, morning
```

確かさ（はっきり・たぶん・不明）・不利の度合い（大・小・不明）と、今回の条件で消えているかは保存しない。カードに付けるたびに計算する。
カードには `entries[].kaiko`（新しい順）として付く。

- 2026-08-09〜12-29 の77レースは 2026-12-31 にさかのぼって書いた。**書き手は後の結果を知り得たので、効いた証拠には数えない。**
- `202605050711`（キャピタルS）はリステッド競走で対象外だが、書いたものを残している。
