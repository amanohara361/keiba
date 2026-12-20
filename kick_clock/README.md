# キックの時計（Cloudflare Workers Cron）

Routine 6本（検算キック3本・収集キック3本）と `check_follow.yml`（発走12分前の目覚まし）の役を、
**毎分1回起きる時計1本**にまとめる。やるのは `workflow_dispatch` を押すことだけで、
取得・検算・メールは今までどおり Actions が行う。予定表は `src/plan.js`、テストは `test/plan.test.js`。

## 何を起こすか（JST）

| ワークフロー | 曜日 | 時刻 |
|---|---|---|
| `card.yml` | 金土 / 土日 | 21:07 / 01:07・03:07 |
| `bias.yml` | 土日 | 11:37・21:37 |
| `nar_card.yml` | 毎日 | 04:07・06:07 |
| `nar_bias.yml` | 毎日 | 18:07・19:07（今は schedule だけで、遅れて着いていた） |
| `check.yml` | 土日（＋買い目に中央のレースがある日） | 10:07・12:07・13:07・14:07・15:07 |
| `nar_check.yml` | 毎日 | 14:07・16:07・18:37・19:37 |
| 検算（発走前） | 買い目のある日 | `data/bets/<日付>.json` の各レースの発走12分前（定時と4分以内なら定時に任せる） |

- 検算はすべて `from_follow=true` で起こす。check.yml / nar_check.yml はこのとき `follow.py kick` を呼ばないので、
  今の目覚まし（check_follow.yml）とは二重にならない。定時は `quiet=false`、発走前は `quiet=true`（follow.py と同じ）。
- 「対象レースがあるか」「発走済みか」は今までどおりワークフロー側が判断する。

## 現状（2026-12-20）

12/19・20 の shadow で、全予定が分ちょうどに記録され、取りこぼしゼロ（同じ2日で今の目覚ましは2回取りこぼし、Routine の定時は5分遅れ）。
live に切り替え、`follow.py` の `KICK_ENABLED` を False にした（検算から目覚ましを起こさない）。

## 切り替えの段取り（すぐ戻せる順）

1. **shadow（並走・照合）**：`MODE = "shadow"` のまま deploy。起こすはずのものをログに書くだけで、本番には触らない。
   1週末ぶん、Cloudflare のログ（Workers → keiba-kick-clock → Logs）と、Actions の実行記録（Routine と目覚ましが起こした run）を照合する。
2. **live（本番）**：`MODE = "live"` にして deploy し、**同じ日に** claude.ai の Routine 6本を無効にする（削除しない）。
   片方だけだと検算が二重になる（「問題なし」のメールが2通）か、無くなる。
   `nar_bias.yml` は時計と schedule の2回走るが、上書きなので害は無い。`review.yml` は時計に入れていない（週次メールが2通になるため）。
3. 数週問題なければ、Routine 6本を削除し、`check.yml` の `follow.py kick` と `check_follow.yml` を片付ける（別PR）。

**戻し方**：`MODE = "off"`（ダッシュボードの変数を書き換えるだけで即時）にして、Routine 6本を有効に戻し、
`follow.py` の `KICK_ENABLED` を `True` に戻す（目覚ましが発走前の検算を起こすようになる）。
各ワークフローの `schedule:` は保険として残したまま。

## 作り方（初回だけ）

1. Cloudflare の無料アカウントを作る。
2. GitHub で fine-grained token を作る：Repository access = `amanohara361/keiba` のみ、
   Permissions = Actions: Read and write ／ Contents: Read-only。期限は1年など（切れる前に更新）。
3. PC か Codespaces で：
   ```
   cd kick_clock
   npx wrangler login
   npx wrangler secret put GITHUB_TOKEN     # 2. の token を貼る
   npx wrangler secret put STATUS_KEY       # 任意。予定表を見るときの合言葉
   npx wrangler deploy
   ```
4. 確かめる：`https://keiba-kick-clock.<あなたのサブドメイン>.workers.dev/status?key=<合言葉>` に今日の予定が出る。
   `&date=2026-12-19` で別の日も見られる。

## 費用・上限

無料プランで足りる：Cron トリガーは1本（上限5本）、呼び出しは1日1,440回（上限10万回）。GitHub API は
買い目ファイルの読み込みが 09:00〜21:30 の毎分（約750回/日）と dispatch で、上限（5,000回/時）に遠い。
