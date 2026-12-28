# オッズを伏せた印の影の記録

`blind_marks.py` が書く。開催日×開催場で1ファイル（`2027-01-09_中山.json`）。**本番の印・勝率・買い目には使わない。**

| 欄 | 中身 |
|---|---|
| `runs[]` | 印付けの1回分。`sealed_at`（オッズを出す前に記録した時刻）・`race_ids`・`model`・`effort`・`source`（`hook`＝Claude Code がフックに渡した値、`env`＝環境変数で effort だけ、`null`＝取れなかった）・`agent_id`・`skipped`（飛ばした理由） |
| `races.<race_id>.run` | `runs` の何番目か |
| `races.<race_id>.blind_marks` / `blind_probabilities` / `materials` | オッズを見ずに書いた印・全頭の勝率（合計1）・材料（区分・向き・強さ） |
| `races.<race_id>.odds_seen` | オッズや今回の人気を見てしまった回は `true`。判定から外す |
| `races.<race_id>.market` | 朝の市場の勝率と、市場を土台にした影の勝率（`coef_version` の係数。v0 は全部0で市場と同じ） |

取れなかったモデルの版・effort は「不明」。後から推測で埋めない。判定の決まりは `blind_edge.py` と決定ログ 2026-12-28。
