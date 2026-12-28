# 記録のデータベース（Cloudflare D1）

検算とオッズの記録を、git に加えてデータベースにも残す（新システム移行の段階2。理由は `docs/決定ログ.md` 2026-12-28）。

```
検算など（今までどおり git に記録）
   └ 終わると record_db.yml が起きる → record_db.py sync   … git の記録を写す
                                      → record_db.py verify … 読み戻して git と比べる
                                             │ GitHub の身分証（OIDC）を見せる
                                             ▼
                                   受け口 record_db/src（Workers）→ D1 の records 表
```

- **合言葉（API トークン）は無い。** GitHub が実行ごとに発行する短命の身分証を受け口が確かめ、
  `amanohara361/keiba` の main で動く Actions だけを通す（`src/oidc.js`）。
- 受け口に消す機能は無い。間違えて直した場合も D1 の Time Travel（無料枠で7日前まで）で戻せる。
- 時計（`kick_clock/`）とは別の Worker なので、こちらの deploy や不調は検算の起動に影響しない。
- 表の形は `record_db.py` の冒頭。中を見るときは Cloudflare の画面（Storage & Databases → D1 → `keiba-records` → Console）：
  `SELECT at, payload->>'name', payload->>'expected_value' FROM records WHERE kind='check' AND day='2026-12-27' AND race_id<>''`

## 置き方（初回だけ）

kick_clock を deploy した PC で：
```
cd record_db
npx wrangler@4 deploy
```
データベースも同時に作られる。出てきた URL（`https://keiba-record-db.<サブドメイン>.workers.dev`）を
`record_db.py` の `DB_URL` に書いて main に入れ、Actions の「記録をDBに写す」を `since: 2026-08-01` で1回起こすと過去分が入る。
（2026-12-28 に設置済み。）`DB_URL` が空のあいだ、`record_db.py` は何もせず正常に終わる。

## 止め方

Actions の「記録をDBに写す」を無効にする（Disable workflow）だけ。git の記録はそのまま続く。

## 費用・上限（2026-12-28 に公式で確認）

無料枠で足りる。書き込み1日10万行・読み取り1日500万行・1データベース500MB に対し、
8〜12月の記録全部で 8,667行（git のファイルで約17MB）。上限を超えても課金はされず、その日の残りがエラーになる
（git に残っているので、翌日の便が埋める）。
