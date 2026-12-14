# data/morning_odds/

朝の予想が市場推定勝率の基準にした単勝オッズ（JRA 公式）。`python morning_odds.py` が書く（2026-12-14〜）。

```json
{"date": "2026-12-20", "fetched_at": "2026-12-20T07:05:12+09:00",
 "races": {"202606050801": {"source": "jra_official", "updated": "7時03分", "win_odds": {"1": 3.4, "2": 12.0}}}}
```

- 取れなかったレースは書かない。週次レビュー（`bet_rebuild.load_reference_odds`）は前夜のカード（`data/cards/` の `odds.win_odds`）で埋める。
- 使い道は週次レビューの「仮想：券種別の組み方の立て直し案」の案5だけ。主観の上げ幅を「朝の主観 ÷ 朝に見た市場」で測る。
  印・買い目には使わない。根拠は `docs/決定ログ.md` 2026-12-14。
- このフォルダは朝の予想のコミット（`git add data/bets/ data/morning_odds/`）で一緒に入る。README があるのは、
  morning_odds.py を回さなかった日にも `git add` が「パスが無い」で止まらないようにするため。
